import unittest
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from bot.api_client import furmeetsApi
from bot.handlers import associate, create_event
from main import post_shutdown
from telegram.error import TelegramError


class ApiClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_events_and_shutdown(self):
        def respond(request):
            self.assertEqual(request.url.path, "/events")
            return httpx.Response(200, json={"data": [{"description": "Meet"}]})

        client = httpx.AsyncClient(
            base_url="https://example.test", transport=httpx.MockTransport(respond)
        )
        self.addAsyncCleanup(client.aclose)
        with patch("bot.api_client.httpx.AsyncClient", return_value=client):
            api = furmeetsApi()

        self.assertEqual(await api.getEvents(), {"data": [{"description": "Meet"}]})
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


class AssociateHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_associate_replies_with_result(self):
        message = SimpleNamespace(reply_text=AsyncMock())
        with patch("bot.handlers.api.associate", new_callable=AsyncMock) as redeem:
            redeem.return_value = {"success": True}
            await associate(
                SimpleNamespace(message=message, effective_chat=SimpleNamespace(id=-10012345)),
                SimpleNamespace(args=["abc"]),
            )
        redeem.assert_awaited_once_with("abc", -10012345)
        message.reply_text.assert_awaited_once_with("Association result: {'success': True}")

    async def test_associate_requires_a_code(self):
        message = SimpleNamespace(reply_text=AsyncMock())
        with patch("bot.handlers.api.associate", new_callable=AsyncMock) as redeem:
            await associate(SimpleNamespace(message=message), SimpleNamespace(args=[]))
        redeem.assert_not_awaited()
        message.reply_text.assert_awaited_once_with("Please use /assoc <association code>.")

    async def test_associate_reports_api_errors(self):
        message = SimpleNamespace(reply_text=AsyncMock())
        with patch("bot.handlers.api.associate", new_callable=AsyncMock) as redeem:
            redeem.side_effect = ValueError("invalid code")
            await associate(
                SimpleNamespace(message=message, effective_chat=SimpleNamespace(id=-10012345)),
                SimpleNamespace(args=["bad"]),
            )
        message.reply_text.assert_awaited_once_with(
            "Sowwie Error associating, API said: invalid code"
        )


class CreateEventHandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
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
