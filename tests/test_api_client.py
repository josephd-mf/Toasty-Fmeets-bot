import unittest
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

import main
from bot.api_client import furmeetsApi
from bot.handlers import associate, channel_command, confirm_event_clash, create_event, events
from main import post_shutdown
from telegram import Bot, Update
from telegram.error import TelegramError
from telegram.ext import CallbackQueryHandler, CommandHandler, MessageHandler


class ApiClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_api_key_is_sent_on_all_requests(self):
        requests = []

        def respond(request):
            requests.append(request)
            return httpx.Response(200, json={})

        transport = httpx.MockTransport(respond)
        real_async_client = httpx.AsyncClient

        def make_client(**kwargs):
            return real_async_client(transport=transport, **kwargs)

        with patch("bot.api_client.API_KEY", "test-api-key"), \
             patch("bot.api_client.API_URL", "https://example.test"), \
             patch("bot.api_client.httpx.AsyncClient", side_effect=make_client):
            api = furmeetsApi()
        self.addAsyncCleanup(api.close)

        await api.getEvents("123")
        await api.createEvent("123", "Meet", "start", "end")
        await api.getRecentEvents("123")
        await api.getEventClashes("2027-01-30")
        await api.modifyEvent(1, "123", "Meet", "start", "end")
        await api.deleteEvent(1, "123")
        await api.getEventById(1)
        await api.associate("code", "123")

        self.assertEqual(len(requests), 8)
        for request in requests:
            self.assertEqual(request.headers["Authorization"], "Bearer test-api-key")

    async def test_missing_api_key_warns_and_omits_authorization(self):
        with patch("bot.api_client.API_KEY", None), \
             patch("bot.api_client.API_URL", "https://example.test"), \
             self.assertLogs("bot.api_client", level="WARNING") as logs:
            api = furmeetsApi()
        self.addAsyncCleanup(api.close)
        self.assertIn("FURMEETS_API_KEY is not set", logs.output[0])
        self.assertNotIn("Authorization", api.client.headers)

    async def test_events_and_shutdown(self):
        def respond(request):
            self.assertEqual(request.url.path, "/events")
            self.assertEqual(request.url.params["external_id"], "-10012345")
            return httpx.Response(200, json={"data": [{"description": "Meet"}]})

        client = httpx.AsyncClient(
            base_url="https://example.test", transport=httpx.MockTransport(respond)
        )
        self.addAsyncCleanup(client.aclose)
        with patch("bot.api_client.httpx.AsyncClient", return_value=client):
            api = furmeetsApi()

        self.assertEqual(await api.getEvents(-10012345), {"data": [{"description": "Meet"}]})
        with patch("main.api", api):
            await post_shutdown(None)
        self.assertTrue(client.is_closed)

    async def test_associate_sends_parameters_as_query_parameters(self):
        def respond(request):
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.url.path, "/organisation-channels/redeem")
            self.assertEqual(request.url.params["code"], "a+b&c")
            self.assertEqual(request.url.params["platform"], "telegram")
            self.assertEqual(request.url.params["external_id"], "-10012345")
            return httpx.Response(200, json={"success": True})

        client = httpx.AsyncClient(
            base_url="https://example.test", transport=httpx.MockTransport(respond)
        )
        self.addAsyncCleanup(client.aclose)
        with patch("bot.api_client.httpx.AsyncClient", return_value=client):
            api = furmeetsApi()

        self.assertEqual(await api.associate("a+b&c", -10012345), {"success": True})

    async def test_associate_propagates_http_errors(self):
        client = httpx.AsyncClient(
            base_url="https://example.test",
            transport=httpx.MockTransport(lambda request: httpx.Response(400)),
        )
        self.addAsyncCleanup(client.aclose)
        with patch("bot.api_client.httpx.AsyncClient", return_value=client):
            api = furmeetsApi()

        with self.assertRaises(httpx.HTTPStatusError):
            await api.associate("invalid", -10012345)

    async def test_create_event_sends_telegram_payload(self):
        def respond(request):
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.url.path, "/events")
            self.assertEqual(json.loads(request.content), {
                "source": "telegram",
                "external_id": "-10012345",
                "description": "Community meetup",
                "event_start": "2027-01-30 12:00:00",
                "event_end": "2027-01-30 14:00:00",
            })
            return httpx.Response(200, json={"id": 10})

        client = httpx.AsyncClient(
            base_url="https://example.test", transport=httpx.MockTransport(respond)
        )
        self.addAsyncCleanup(client.aclose)
        with patch("bot.api_client.httpx.AsyncClient", return_value=client):
            api = furmeetsApi()
        self.assertEqual(
            await api.createEvent(-10012345, "Community meetup",
                                  "2027-01-30 12:00:00", "2027-01-30 14:00:00"),
            {"id": 10},
        )

    async def test_create_event_propagates_http_errors(self):
        client = httpx.AsyncClient(
            base_url="https://example.test",
            transport=httpx.MockTransport(lambda request: httpx.Response(422)),
        )
        self.addAsyncCleanup(client.aclose)
        with patch("bot.api_client.httpx.AsyncClient", return_value=client):
            api = furmeetsApi()
        with self.assertRaises(httpx.HTTPStatusError):
            await api.createEvent(-10012345, "Meet", "start", "end")

    async def test_clash_query_and_http_errors(self):
        requests = []

        def respond(request):
            requests.append(request)
            if request.url.params.get("date") == "invalid":
                return httpx.Response(422)
            return httpx.Response(200, json=[])

        client = httpx.AsyncClient(
            base_url="https://example.test/api/v1", transport=httpx.MockTransport(respond)
        )
        self.addAsyncCleanup(client.aclose)
        with patch("bot.api_client.httpx.AsyncClient", return_value=client):
            api = furmeetsApi()
        self.assertEqual(await api.getEventClashes("2027-01-30"), [])
        self.assertEqual(await api.getEventClashes("2027-01-30", 7), [])
        self.assertEqual(requests[0].url.path, "/api/v1/events/clash")
        self.assertEqual(dict(requests[0].url.params), {"date": "2027-01-30"})
        self.assertEqual(dict(requests[1].url.params), {"date": "2027-01-30", "exclude_id": "7"})
        with self.assertRaises(httpx.HTTPStatusError):
            await api.getEventClashes("invalid")


class AssociateHandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.message = SimpleNamespace(reply_text=AsyncMock(), sender_chat=None)
        self.update = SimpleNamespace(
            effective_message=self.message,
            effective_chat=SimpleNamespace(id=-10012345, type="supergroup", title="Test"),
            effective_user=SimpleNamespace(id=42),
            channel_post=None,
        )
        self.context = SimpleNamespace(
            args=["abc"],
            bot=SimpleNamespace(get_chat_member=AsyncMock(
                return_value=SimpleNamespace(status="administrator")
            )),
        )

    async def test_associate_replies_with_result(self):
        for status in ("administrator", "creator"):
            with self.subTest(status=status):
                self.context.bot.get_chat_member.return_value.status = status
                self.message.reply_text.reset_mock()
                with patch("bot.handlers.api.associate", new_callable=AsyncMock) as redeem:
                    redeem.return_value = {"verified_at": "today"}
                    await associate(self.update, self.context)
                self.context.bot.get_chat_member.assert_awaited_with(-10012345, 42)
                redeem.assert_awaited_once_with("abc", -10012345)
                self.message.reply_text.assert_awaited_once_with(
                    "Successfuly associated chat Test, at today uwu"
                )

    async def test_associate_requires_a_code(self):
        self.context.args = []
        with patch("bot.handlers.api.associate", new_callable=AsyncMock) as redeem:
            await associate(self.update, self.context)
        redeem.assert_not_awaited()
        self.message.reply_text.assert_awaited_once_with("Please use /assoc <association code>.")

    async def test_associate_reports_api_errors(self):
        with patch("bot.handlers.api.associate", new_callable=AsyncMock) as redeem:
            redeem.side_effect = ValueError("invalid code")
            await associate(self.update, self.context)
        self.message.reply_text.assert_awaited_once_with(
            "Sowwie Error associating, API said: invalid code"
        )

    async def test_rejects_non_admin_private_anonymous_and_failed_lookup(self):
        for case in ("member", "private", "anonymous", "missing_user", "lookup_failure"):
            with self.subTest(case=case):
                self.setUp()
                if case == "member":
                    self.context.bot.get_chat_member.return_value.status = "member"
                elif case == "private":
                    self.update.effective_chat.type = "private"
                elif case == "anonymous":
                    self.message.sender_chat = SimpleNamespace(id=-10012345)
                elif case == "missing_user":
                    self.update.effective_user = None
                else:
                    self.context.bot.get_chat_member.side_effect = TelegramError("unavailable")
                with patch("bot.handlers.api.associate", new_callable=AsyncMock) as redeem:
                    await associate(self.update, self.context)
                redeem.assert_not_awaited()
                self.message.reply_text.assert_awaited_once()

    async def test_channel_post_can_associate(self):
        self.update.effective_chat.type = "channel"
        self.update.effective_user = None
        self.update.channel_post = self.message
        with patch("bot.handlers.api.associate", new_callable=AsyncMock) as redeem:
            redeem.return_value = {"verified_at": "today"}
            await associate(self.update, self.context)
        redeem.assert_awaited_once_with("abc", -10012345)
        self.context.bot.get_chat_member.assert_not_awaited()

    async def test_channel_without_channel_post_is_rejected(self):
        self.update.effective_chat.type = "channel"
        with patch("bot.handlers.api.associate", new_callable=AsyncMock) as redeem:
            await associate(self.update, self.context)
        redeem.assert_not_awaited()


class EventHandlerTests(unittest.IsolatedAsyncioTestCase):
    def test_remove_event_command_is_registered(self):
        app = MagicMock()
        builder = MagicMock()
        builder.token.return_value = builder
        builder.post_shutdown.return_value = builder
        builder.build.return_value = app
        with patch("main.ApplicationBuilder", return_value=builder):
            main.main()
        self.assertTrue(any(
            isinstance(call.args[0], CommandHandler)
            and "removeevent" in call.args[0].commands
            and call.args[0].callback is main.remove_event
            for call in app.add_handler.call_args_list
        ))
        self.assertTrue(any(
            isinstance(call.args[0], CallbackQueryHandler)
            and call.args[0].callback is main.select_event_to_remove
            and call.args[0].pattern.match("removeevent:7")
            and not call.args[0].pattern.match("modifyevent:7")
            for call in app.add_handler.call_args_list
        ))
        self.assertTrue(any(
            isinstance(call.args[0], CallbackQueryHandler)
            and call.args[0].callback is main.confirm_event_clash
            and call.args[0].pattern.match("eventclash:continue:token")
            for call in app.add_handler.call_args_list
        ))

    async def test_events_passes_chat_id(self):
        message = SimpleNamespace(reply_text=AsyncMock())
        update = SimpleNamespace(effective_message=message, effective_chat=SimpleNamespace(id=-10012345))
        with patch("bot.handlers.api.getEvents", new_callable=AsyncMock) as get_events:
            get_events.return_value = {"data": [
                {"description": "Meet", "event_start": "start", "event_end": "end"}
            ]}
            await events(update, SimpleNamespace())
        get_events.assert_awaited_once_with(-10012345)
        message.reply_text.assert_awaited_once_with(
            "Upcoming furmeets events:\n- Meet on start to end\n"
        )

    async def test_channel_command_dispatches_and_respects_bot_name(self):
        message = SimpleNamespace(text="/assoc@TestBot abc", reply_text=AsyncMock())
        update = SimpleNamespace(
            channel_post=message, effective_message=message,
            effective_chat=SimpleNamespace(id=-10012345, type="channel", title="Test"),
            effective_user=None,
        )
        context = SimpleNamespace(bot=SimpleNamespace(username="TestBot"))
        with patch("bot.handlers.api.associate", new_callable=AsyncMock) as redeem:
            redeem.return_value = {"verified_at": "today"}
            await channel_command(update, context)
            redeem.assert_awaited_once_with("abc", -10012345)
            message.text = "/assoc@OtherBot abc"
            await channel_command(update, context)
            redeem.assert_awaited_once()

        message.text = "/events"
        with patch("bot.handlers.api.getEvents", new_callable=AsyncMock) as get_events:
            get_events.return_value = {"data": []}
            await channel_command(update, context)
        get_events.assert_awaited_once_with(-10012345)

    def test_channel_post_filter_matches_unedited_commands(self):
        app = MagicMock()
        builder = MagicMock()
        builder.token.return_value = builder
        builder.post_shutdown.return_value = builder
        builder.build.return_value = app
        with patch("main.ApplicationBuilder", return_value=builder):
            main.main()
        handler = next(
            call.args[0] for call in app.add_handler.call_args_list
            if isinstance(call.args[0], MessageHandler)
        )
        bot = Bot("123:ABC")
        data = {
            "update_id": 1,
            "channel_post": {
                "message_id": 1, "date": 0,
                "chat": {"id": -10012345, "type": "channel", "title": "Test"},
                "text": "/assoc abc",
            },
        }
        self.assertTrue(handler.check_update(Update.de_json(data, bot)))
        data["edited_channel_post"] = data.pop("channel_post")
        self.assertFalse(handler.check_update(Update.de_json(data, bot)))


class CreateEventHandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        clash_patch = patch("bot.handlers.api.getEventClashes", new_callable=AsyncMock)
        self.clashes = clash_patch.start()
        self.clashes.return_value = []
        self.addCleanup(clash_patch.stop)
        self.message = SimpleNamespace(
            text="/createevent 2027-01-30 12:00:00 | 2027-01-30 14:00:00 | Community meetup",
            sender_chat=None,
            reply_text=AsyncMock(),
        )
        self.update = SimpleNamespace(
            effective_message=self.message,
            effective_chat=SimpleNamespace(id=-10012345, type="supergroup"),
            effective_user=SimpleNamespace(id=42),
        )
        self.context = SimpleNamespace(
            user_data={},
            bot=SimpleNamespace(get_chat_member=AsyncMock(
                return_value=SimpleNamespace(status="administrator")
            ))
        )

    async def test_admin_and_owner_can_create_event(self):
        for status in ("administrator", "creator"):
            with self.subTest(status=status):
                self.context.bot.get_chat_member.return_value.status = status
                with patch("bot.handlers.api.createEvent", new_callable=AsyncMock) as create:
                    await create_event(self.update, self.context)
                self.context.bot.get_chat_member.assert_awaited_with(-10012345, 42)
                create.assert_awaited_once_with(
                    -10012345, "Community meetup",
                    "2027-01-30 12:00:00", "2027-01-30 14:00:00",
                )
                self.clashes.assert_awaited_with("2027-01-30", None)
                self.message.reply_text.assert_awaited_with("Event created successfully!")

    async def test_rejects_non_admin_private_and_anonymous_messages(self):
        for case in ("member", "private", "anonymous", "missing_user"):
            with self.subTest(case=case):
                self.setUp()
                if case == "member":
                    self.context.bot.get_chat_member.return_value.status = "member"
                elif case == "private":
                    self.update.effective_chat.type = "private"
                elif case == "anonymous":
                    self.message.sender_chat = SimpleNamespace(id=-10012345)
                else:
                    self.update.effective_user = None
                with patch("bot.handlers.api.createEvent", new_callable=AsyncMock) as create:
                    await create_event(self.update, self.context)
                create.assert_not_awaited()
                self.message.reply_text.assert_awaited_once()

    async def test_rejects_invalid_fields(self):
        for text in (
            "/createevent",
            "/createevent 3 | 2027-01-30 12:00:00 | 2027-01-30 14:00:00 | Meet",
            "/createevent invalid | 2027-01-30 14:00:00 | Meet",
            "/createevent 2027-01-30 12:00:00 | 2027-01-30 14:00:00 | ",
        ):
            with self.subTest(text=text):
                self.message.text = text
                self.message.reply_text.reset_mock()
                with patch("bot.handlers.api.createEvent", new_callable=AsyncMock) as create:
                    await create_event(self.update, self.context)
                create.assert_not_awaited()
                self.message.reply_text.assert_awaited_once()

    async def test_description_can_contain_separator(self):
        self.message.text += " | bring snacks"
        with patch("bot.handlers.api.createEvent", new_callable=AsyncMock) as create:
            await create_event(self.update, self.context)
        create.assert_awaited_once_with(
            -10012345, "Community meetup | bring snacks",
            "2027-01-30 12:00:00", "2027-01-30 14:00:00",
        )

    async def test_telegram_failure_fails_closed(self):
        self.context.bot.get_chat_member.side_effect = TelegramError("unavailable")
        with patch("bot.handlers.api.createEvent", new_callable=AsyncMock) as create:
            await create_event(self.update, self.context)
        create.assert_not_awaited()
        self.message.reply_text.assert_awaited_once_with(
            "Sowwie, I couldn't verify your administrator status."
        )

    async def test_api_failure_is_reported(self):
        with patch("bot.handlers.api.createEvent", new_callable=AsyncMock) as create:
            create.side_effect = httpx.ConnectError("unavailable")
            await create_event(self.update, self.context)
        self.message.reply_text.assert_awaited_once_with(
            "Sowwie, error creating event: unavailable"
        )

    async def test_clash_requires_confirmation_and_is_single_use(self):
        self.clashes.return_value = [
            {"description": "Other meet", "event_start": "2027-01-30 09:00:00"}
        ]
        with patch("bot.handlers.api.createEvent", new_callable=AsyncMock) as create:
            await create_event(self.update, self.context)
            create.assert_not_awaited()
            reply = self.message.reply_text.await_args
            self.assertIn("2027-01-30 09:00:00: Other meet", reply.args[0])
            button = reply.kwargs["reply_markup"].inline_keyboard[0][0]
            self.update.callback_query = SimpleNamespace(data=button.callback_data, answer=AsyncMock())
            await confirm_event_clash(self.update, self.context)
            await confirm_event_clash(self.update, self.context)
        create.assert_awaited_once_with(
            -10012345, "Community meetup", "2027-01-30 12:00:00", "2027-01-30 14:00:00"
        )
        self.assertIn("unavailable", self.message.reply_text.await_args.args[0])

    async def test_cancel_and_other_user_cannot_submit(self):
        self.clashes.return_value = [
            {"description": "Other meet", "event_start": "2027-01-30 09:00:00"}
        ]
        with patch("bot.handlers.api.createEvent", new_callable=AsyncMock) as create:
            await create_event(self.update, self.context)
            buttons = self.message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard[0]
            self.update.callback_query = SimpleNamespace(data=buttons[0].callback_data, answer=AsyncMock())
            self.update.effective_user.id = 43
            await confirm_event_clash(self.update, self.context)
            self.assertIn("unavailable", self.message.reply_text.await_args.args[0])
            self.update.effective_user.id = 42
            self.update.effective_chat.id = -10099999
            await confirm_event_clash(self.update, self.context)
            self.assertIn("unavailable", self.message.reply_text.await_args.args[0])
            self.update.effective_chat.id = -10012345
            self.update.callback_query.data = buttons[1].callback_data
            await confirm_event_clash(self.update, self.context)
            self.update.callback_query.data = buttons[0].callback_data
            await confirm_event_clash(self.update, self.context)
        create.assert_not_awaited()

    async def test_check_failures_do_not_create(self):
        for result in (httpx.ConnectError("unavailable"), {"data": []}, [{}]):
            with self.subTest(result=result):
                self.message.reply_text.reset_mock()
                self.clashes.reset_mock(side_effect=True, return_value=True)
                if isinstance(result, Exception):
                    self.clashes.side_effect = result
                else:
                    self.clashes.return_value = result
                with patch("bot.handlers.api.createEvent", new_callable=AsyncMock) as create:
                    await create_event(self.update, self.context)
                create.assert_not_awaited()
                self.assertIn("Sowwie", self.message.reply_text.await_args.args[0])

    async def test_confirmation_expiry_and_admin_recheck(self):
        self.clashes.return_value = [
            {"description": "Other meet", "event_start": "2027-01-30 09:00:00"}
        ]
        with patch("bot.handlers.api.createEvent", new_callable=AsyncMock) as create:
            with patch("bot.handlers.time.monotonic", return_value=100):
                await create_event(self.update, self.context)
            button = self.message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0]
            self.update.callback_query = SimpleNamespace(data=button.callback_data, answer=AsyncMock())
            self.context.bot.get_chat_member.return_value.status = "member"
            with patch("bot.handlers.time.monotonic", return_value=101):
                await confirm_event_clash(self.update, self.context)
            self.context.bot.get_chat_member.return_value.status = "administrator"
            with patch("bot.handlers.time.monotonic", return_value=1000):
                await confirm_event_clash(self.update, self.context)
            self.assertIn("expired", self.message.reply_text.await_args.args[0])
        create.assert_not_awaited()
