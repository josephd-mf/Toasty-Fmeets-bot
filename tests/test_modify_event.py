import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from telegram.error import TelegramError

from bot.api_client import furmeetsApi
from bot.handlers import modify_event, remove_event, select_event_to_modify


EVENT = {
    "id": 7,
    "description": "Meet <friends> | snacks",
    "event_start": "2027-01-30 12:00:00",
    "event_end": "2027-01-30 14:00:00",
}


class ModifyEventApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_recent_and_update_requests(self):
        def respond(request):
            if request.method == "GET":
                self.assertEqual(request.url.path, "/api/v1/events/recent")
                self.assertEqual(request.url.params["external_id"], "-10012345")
                return httpx.Response(200, json=[EVENT])
            self.assertEqual(request.method, "PUT")
            self.assertEqual(request.url.path, "/api/v1/events/7")
            self.assertEqual(json.loads(request.content), {
                "source": "telegram",
                "external_id": "-10012345",
                "description": EVENT["description"],
                "event_start": EVENT["event_start"],
                "event_end": EVENT["event_end"],
            })
            return httpx.Response(200, json=EVENT)

        client = httpx.AsyncClient(
            base_url="https://example.test/api/v1",
            transport=httpx.MockTransport(respond),
        )
        self.addAsyncCleanup(client.aclose)
        with patch("bot.api_client.httpx.AsyncClient", return_value=client):
            api = furmeetsApi()
        self.assertEqual(await api.getRecentEvents(-10012345), [EVENT])
        self.assertEqual(await api.modifyEvent(
            7, -10012345, EVENT["description"], EVENT["event_start"], EVENT["event_end"]
        ), EVENT)

    async def test_update_propagates_http_error(self):
        client = httpx.AsyncClient(
            base_url="https://example.test/api/v1",
            transport=httpx.MockTransport(lambda request: httpx.Response(403)),
        )
        self.addAsyncCleanup(client.aclose)
        with patch("bot.api_client.httpx.AsyncClient", return_value=client):
            api = furmeetsApi()
        with self.assertRaises(httpx.HTTPStatusError):
            await api.modifyEvent(7, -10012345, "Meet", "start", "end")


class ModifyEventHandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        enabled = patch.dict("os.environ", {"FURMEETS_MODIFYEVENT_ENABLED": "true"})
        enabled.start()
        self.addCleanup(enabled.stop)
        self.message = SimpleNamespace(
            text="/modifyevent",
            sender_chat=None,
            reply_text=AsyncMock(),
        )
        self.update = SimpleNamespace(
            effective_message=self.message,
            effective_chat=SimpleNamespace(id=-10012345, type="supergroup"),
            effective_user=SimpleNamespace(id=42),
        )
        self.context = SimpleNamespace(
            bot=SimpleNamespace(get_chat_member=AsyncMock(
                return_value=SimpleNamespace(status="administrator")
            ))
        )

    async def test_recent_buttons_and_copyable_selection(self):
        with patch("bot.handlers.api.getRecentEvents", new_callable=AsyncMock) as recent:
            recent.return_value = [EVENT]
            await modify_event(self.update, self.context)
            recent.assert_awaited_once_with(-10012345)
            keyboard = self.message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard
            self.assertEqual(keyboard[0][0].callback_data, "modifyevent:7")
            self.update.callback_query = SimpleNamespace(
                data=keyboard[0][0].callback_data, answer=AsyncMock()
            )
            self.message.reply_text.reset_mock()
            await select_event_to_modify(self.update, self.context)
        self.assertEqual(recent.await_count, 2)
        self.update.callback_query.answer.assert_awaited_once()
        reply = self.message.reply_text.await_args
        self.assertEqual(
            reply.args[0],
            "Copy and edit this command:\n"
            "<code>/modifyevent 7 | 2027-01-30 12:00:00 | "
            "2027-01-30 14:00:00 | Meet &lt;friends&gt; | snacks</code>",
        )
        self.assertEqual(reply.kwargs["parse_mode"], "HTML")
        button = reply.kwargs["reply_markup"].inline_keyboard[0][0]
        self.assertEqual(button.text, "Copy command")
        self.assertEqual(
            button.copy_text.text,
            "/modifyevent 7 | 2027-01-30 12:00:00 | "
            "2027-01-30 14:00:00 | Meet <friends> | snacks",
        )

    async def test_copy_button_length_limit_and_manual_fallback(self):
        prefix = "/modifyevent 7 | 2027-01-30 12:00:00 | 2027-01-30 14:00:00 | "
        self.update.callback_query = SimpleNamespace(data="modifyevent:7", answer=AsyncMock())
        for length in (256, 257):
            with self.subTest(length=length):
                self.message.reply_text.reset_mock()
                description = "x" * (length - len(prefix) - 1) + "\U0001f43e"
                event = {**EVENT, "description": description}
                with patch("bot.handlers.api.getRecentEvents", new_callable=AsyncMock) as recent:
                    recent.return_value = [event]
                    await select_event_to_modify(self.update, self.context)
                reply = self.message.reply_text.await_args
                self.assertIn(f"<code>{prefix}{description}</code>", reply.args[0])
                if length == 256:
                    button = reply.kwargs["reply_markup"].inline_keyboard[0][0]
                    self.assertEqual(button.copy_text.text, prefix + description)
                else:
                    self.assertIn("exceeds Telegram's 256-character", reply.args[0])
                    self.assertNotIn("reply_markup", reply.kwargs)

    async def test_modifies_event_with_description_separator(self):
        self.message.text = (
            "/modifyevent 7 | 2027-01-30 12:00:00 | "
            "2027-01-30 14:00:00 | Meet <friends> | snacks"
        )
        with patch("bot.handlers.api.modifyEvent", new_callable=AsyncMock) as modify:
            await modify_event(self.update, self.context)
        modify.assert_awaited_once_with(
            7, -10012345, EVENT["description"], EVENT["event_start"], EVENT["event_end"]
        )
        self.message.reply_text.assert_awaited_once_with("Event modified successfully!")

    async def test_rejects_unauthorised_or_invalid_requests(self):
        for case in ("member", "anonymous", "private", "lookup_failure", "bad_id", "bad_date"):
            with self.subTest(case=case):
                self.setUp()
                self.message.text = (
                    "/modifyevent 7 | 2027-01-30 12:00:00 | 2027-01-30 14:00:00 | Meet"
                )
                if case == "member":
                    self.context.bot.get_chat_member.return_value.status = "member"
                elif case == "anonymous":
                    self.message.sender_chat = SimpleNamespace(id=-10012345)
                elif case == "private":
                    self.update.effective_chat.type = "private"
                elif case == "lookup_failure":
                    self.context.bot.get_chat_member.side_effect = TelegramError("unavailable")
                elif case == "bad_id":
                    self.message.text = self.message.text.replace(" 7 |", " ../7 |")
                else:
                    self.message.text = self.message.text.replace("12:00:00", "12:00")
                with patch("bot.handlers.api.modifyEvent", new_callable=AsyncMock) as modify:
                    await modify_event(self.update, self.context)
                modify.assert_not_awaited()
                self.message.reply_text.assert_awaited_once()

    async def test_recent_errors_and_empty_list(self):
        for result, expected in (
            ([], "Sowwie, no recent events found."),
            ({"data": []}, "Sowwie, the API returned an invalid response."),
            (httpx.ConnectError("unavailable"), "Sowwie, error fetching recent events: unavailable"),
        ):
            with self.subTest(result=result):
                self.setUp()
                with patch("bot.handlers.api.getRecentEvents", new_callable=AsyncMock) as recent:
                    if isinstance(result, Exception):
                        recent.side_effect = result
                    else:
                        recent.return_value = result
                    await modify_event(self.update, self.context)
                self.message.reply_text.assert_awaited_once_with(expected)

    async def test_selection_rechecks_admin_and_recent_membership(self):
        self.update.callback_query = SimpleNamespace(data="modifyevent:7", answer=AsyncMock())
        self.context.bot.get_chat_member.return_value.status = "member"
        with patch("bot.handlers.api.getRecentEvents", new_callable=AsyncMock) as recent:
            await select_event_to_modify(self.update, self.context)
        recent.assert_not_awaited()
        self.context.bot.get_chat_member.return_value.status = "administrator"
        self.message.reply_text.reset_mock()
        with patch("bot.handlers.api.getRecentEvents", new_callable=AsyncMock) as recent:
            recent.return_value = []
            await select_event_to_modify(self.update, self.context)
        self.message.reply_text.assert_awaited_once_with(
            "That event is no longer in the recent list. Use /modifyevent again."
        )

    async def test_update_error_is_reported(self):
        self.message.text = (
            "/modifyevent 7 | 2027-01-30 12:00:00 | 2027-01-30 14:00:00 | Meet"
        )
        with patch("bot.handlers.api.modifyEvent", new_callable=AsyncMock) as modify:
            modify.side_effect = httpx.ConnectError("unavailable")
            await modify_event(self.update, self.context)
        self.message.reply_text.assert_awaited_once_with(
            "Sowwie, error modifying event: unavailable"
        )

    async def test_update_is_disabled_until_explicitly_enabled(self):
        self.message.text = (
            "/modifyevent 7 | 2027-01-30 12:00:00 | 2027-01-30 14:00:00 | Meet"
        )
        with patch.dict("os.environ", {"FURMEETS_MODIFYEVENT_ENABLED": "false"}):
            with patch("bot.handlers.api.modifyEvent", new_callable=AsyncMock) as modify:
                await modify_event(self.update, self.context)
        modify.assert_not_awaited()
        self.message.reply_text.assert_awaited_once_with(
            "Event modification is disabled until the API's organisation check is enabled."
        )


class RemoveEventApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_delete_sends_telegram_payload_and_accepts_empty_response(self):
        def respond(request):
            self.assertEqual(request.method, "DELETE")
            self.assertEqual(request.url.path, "/api/v1/events/7")
            self.assertEqual(json.loads(request.content), {
                "source": "telegram",
                "external_id": "-10012345",
            })
            return httpx.Response(204)

        client = httpx.AsyncClient(
            base_url="https://example.test/api/v1",
            transport=httpx.MockTransport(respond),
        )
        self.addAsyncCleanup(client.aclose)
        with patch("bot.api_client.httpx.AsyncClient", return_value=client):
            api = furmeetsApi()
        self.assertIsNone(await api.deleteEvent(7, -10012345))

    async def test_delete_propagates_http_error(self):
        client = httpx.AsyncClient(
            base_url="https://example.test",
            transport=httpx.MockTransport(lambda request: httpx.Response(403)),
        )
        self.addAsyncCleanup(client.aclose)
        with patch("bot.api_client.httpx.AsyncClient", return_value=client):
            api = furmeetsApi()
        with self.assertRaises(httpx.HTTPStatusError):
            await api.deleteEvent(7, -10012345)


class RemoveEventHandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.message = SimpleNamespace(
            text="/removeevent", sender_chat=None, reply_text=AsyncMock()
        )
        self.update = SimpleNamespace(
            effective_message=self.message,
            effective_chat=SimpleNamespace(id=-10012345, type="supergroup"),
            effective_user=SimpleNamespace(id=42),
        )
        self.context = SimpleNamespace(
            bot=SimpleNamespace(get_chat_member=AsyncMock(
                return_value=SimpleNamespace(status="administrator")
            ))
        )

    async def test_lists_recent_events_without_deleting(self):
        with patch("bot.handlers.api.getRecentEvents", new_callable=AsyncMock) as recent:
            with patch("bot.handlers.api.deleteEvent", new_callable=AsyncMock) as delete:
                recent.return_value = [EVENT]
                await remove_event(self.update, self.context)
        recent.assert_awaited_once_with(-10012345)
        delete.assert_not_awaited()
        self.message.reply_text.assert_awaited_once_with(
            "Recent events:\n7: Meet <friends> | snacks\n"
            "Use /removeevent <id> to delete an event."
        )

    async def test_admin_and_owner_can_delete(self):
        self.message.text = "/removeevent 7"
        for status in ("administrator", "creator"):
            with self.subTest(status=status):
                self.context.bot.get_chat_member.return_value.status = status
                self.message.reply_text.reset_mock()
                with patch("bot.handlers.api.deleteEvent", new_callable=AsyncMock) as delete:
                    await remove_event(self.update, self.context)
                delete.assert_awaited_once_with(7, -10012345)
                self.message.reply_text.assert_awaited_once_with("Event removed successfully!")

    async def test_rejects_unauthorised_and_invalid_requests(self):
        for case in ("member", "anonymous", "private", "lookup_failure", "bad_id",
                     "zero", "unicode_id", "extra_argument"):
            with self.subTest(case=case):
                self.setUp()
                self.message.text = "/removeevent 7"
                if case == "member":
                    self.context.bot.get_chat_member.return_value.status = "member"
                elif case == "anonymous":
                    self.message.sender_chat = SimpleNamespace(id=-10012345)
                elif case == "private":
                    self.update.effective_chat.type = "private"
                elif case == "lookup_failure":
                    self.context.bot.get_chat_member.side_effect = TelegramError("unavailable")
                elif case == "bad_id":
                    self.message.text = "/removeevent ../7"
                elif case == "zero":
                    self.message.text = "/removeevent 0"
                elif case == "unicode_id":
                    self.message.text = "/removeevent \u0667"
                else:
                    self.message.text = "/removeevent 7 extra"
                with patch("bot.handlers.api.deleteEvent", new_callable=AsyncMock) as delete:
                    await remove_event(self.update, self.context)
                delete.assert_not_awaited()
                self.message.reply_text.assert_awaited_once()

    async def test_recent_errors_and_empty_list(self):
        for result, expected in (
            ([], "Sowwie, no recent events found."),
            ([{"id": True, "description": "Meet"}], "Sowwie, the API returned an invalid response."),
            ({"data": []}, "Sowwie, the API returned an invalid response."),
            (httpx.ConnectError("unavailable"), "Sowwie, error fetching recent events: unavailable"),
        ):
            with self.subTest(result=result):
                self.message.reply_text.reset_mock()
                with patch("bot.handlers.api.getRecentEvents", new_callable=AsyncMock) as recent:
                    if isinstance(result, Exception):
                        recent.side_effect = result
                    else:
                        recent.return_value = result
                    await remove_event(self.update, self.context)
                self.message.reply_text.assert_awaited_once_with(expected)

    async def test_delete_error_is_reported(self):
        self.message.text = "/removeevent 7"
        with patch("bot.handlers.api.deleteEvent", new_callable=AsyncMock) as delete:
            delete.side_effect = httpx.ConnectError("unavailable")
            await remove_event(self.update, self.context)
        self.message.reply_text.assert_awaited_once_with(
            "Sowwie, error removing event: unavailable"
        )
