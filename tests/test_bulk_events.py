import csv
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from telegram import Bot, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, MessageHandler

import main
from bot.bulk_events import bulk_create_events, confirm_bulk_event, parse_events


HEADER = "description,event_start,event_end\n"
ROW = "Meet,2027-01-30 12:00:00,2027-01-30 14:00:00\n"


class BulkCsvTests(unittest.TestCase):
    def test_exact_headers_and_record_limit(self):
        self.assertEqual(len(parse_events((HEADER + ROW * 25).encode())), 25)
        for data in (
            "event_start,description,event_end\n" + ROW,
            "description,event_start,event_end,extra\n" + ROW,
            "description,event_start,event_end_typo\n" + ROW,
            HEADER,
            HEADER + ROW * 26,
            HEADER + "Meet,invalid,2027-01-30 14:00:00\n",
            HEADER + ",2027-01-30 12:00:00,2027-01-30 14:00:00\n",
            HEADER + ROW.rstrip() + ",extra\n",
        ):
            with self.subTest(data=data[:80]), self.assertRaises(ValueError):
                parse_events(data.encode())

    def test_quoted_fields_and_utf8_bom(self):
        events = parse_events(
            ('\ufeff' + HEADER + '"Meet, friends",2027-01-30 12:00:00,2027-01-30 14:00:00\n')
            .encode("utf-8")
        )
        self.assertEqual(events[0][0], "Meet, friends")

    def test_malformed_csv_is_rejected(self):
        with self.assertRaises(csv.Error):
            parse_events((HEADER + '"unclosed').encode())

    def test_handlers_registered(self):
        app = MagicMock()
        builder = MagicMock()
        builder.token.return_value = builder
        builder.post_shutdown.return_value = builder
        builder.build.return_value = app
        with patch("main.ApplicationBuilder", return_value=builder):
            main.main()
        handlers = [call.args[0] for call in app.add_handler.call_args_list]
        self.assertTrue(any(
            isinstance(handler, CommandHandler)
            and "bulkcreateevents" in handler.commands
            and handler.callback is bulk_create_events
            for handler in handlers
        ))
        self.assertTrue(any(
            isinstance(handler, CallbackQueryHandler)
            and handler.callback is confirm_bulk_event
            and handler.pattern.match("bulkcreate:add:token")
            for handler in handlers
        ))

    def test_caption_handler_matches_document_commands(self):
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
            and call.args[0].callback is bulk_create_events
        )
        data = {
            "update_id": 1,
            "message": {
                "message_id": 1, "date": 0,
                "chat": {"id": -10012345, "type": "supergroup", "title": "Test"},
                "from": {"id": 42, "is_bot": False, "first_name": "Admin"},
                "document": {"file_id": "file", "file_unique_id": "unique"},
                "caption": "/bulkcreateevents@TestBot",
            },
        }
        bot = Bot("123:ABC")
        self.assertTrue(handler.check_update(Update.de_json(data, bot)))
        data["message"]["caption"] = "/bulkcreateevents_extra"
        self.assertFalse(handler.check_update(Update.de_json(data, bot)))
        data["message"]["caption"] = "/bulkcreateevents"
        data["edited_message"] = data.pop("message")
        self.assertFalse(handler.check_update(Update.de_json(data, bot)))


class BulkImportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.file = SimpleNamespace(download_as_bytearray=AsyncMock(
            return_value=bytearray((HEADER + ROW).encode())
        ))
        self.document = SimpleNamespace(
            file_name="events.csv", mime_type="text/csv", file_size=100,
            get_file=AsyncMock(return_value=self.file),
        )
        self.message = SimpleNamespace(
            reply_to_message=SimpleNamespace(document=self.document),
            document=None, external_reply=None, caption=None,
            sender_chat=None, reply_text=AsyncMock(),
        )
        self.update = SimpleNamespace(
            effective_message=self.message,
            effective_chat=SimpleNamespace(id=-10012345, type="supergroup"),
            effective_user=SimpleNamespace(id=42),
        )
        self.context = SimpleNamespace(
            user_data={},
            bot=SimpleNamespace(
                username="TestBot",
                get_chat_member=AsyncMock(return_value=SimpleNamespace(status="administrator")),
            ),
        )
        self.clash_patch = patch("bot.bulk_events.api.getEventClashes", new_callable=AsyncMock)
        self.create_patch = patch("bot.bulk_events.api.createEvent", new_callable=AsyncMock)
        self.clashes = self.clash_patch.start()
        self.create = self.create_patch.start()
        self.clashes.return_value = [
            {"description": "Other", "event_start": "2027-01-30 13:00:00"}
        ]
        self.addCleanup(self.clash_patch.stop)
        self.addCleanup(self.create_patch.stop)

    def callback(self, action):
        markup = self.message.reply_text.await_args.kwargs["reply_markup"]
        button = markup.inline_keyboard[0][0 if action == "add" else 1]
        self.update.callback_query = SimpleNamespace(data=button.callback_data, answer=AsyncMock())
        return button.callback_data

    async def test_uploaded_document_caption_is_processed(self):
        self.message.reply_to_message = None
        self.message.document = self.document
        self.message.caption = "/bulkcreateevents@TestBot"
        await bulk_create_events(self.update, self.context)
        self.document.get_file.assert_awaited_once()
        self.clashes.assert_awaited_once_with("2027-01-30")
        self.assertIn("Event 1 of 1", self.message.reply_text.await_args.args[0])

    async def test_caption_upload_still_requires_admin_and_valid_metadata(self):
        self.message.reply_to_message = None
        self.message.document = self.document
        self.message.caption = "/bulkcreateevents"
        self.context.bot.get_chat_member.return_value.status = "member"
        await bulk_create_events(self.update, self.context)
        self.document.get_file.assert_not_awaited()
        self.context.bot.get_chat_member.return_value.status = "administrator"
        self.document.mime_type = "application/pdf"
        await bulk_create_events(self.update, self.context)
        self.document.get_file.assert_not_awaited()
        self.clashes.assert_not_awaited()

    async def test_caption_addressed_to_another_bot_is_ignored(self):
        self.message.reply_to_message = None
        self.message.document = self.document
        self.message.caption = "/bulkcreateevents@OtherBot"
        await bulk_create_events(self.update, self.context)
        self.context.bot.get_chat_member.assert_not_awaited()
        self.document.get_file.assert_not_awaited()
        self.message.reply_text.assert_not_awaited()

    async def test_external_reply_document_is_processed(self):
        self.message.reply_to_message = None
        self.message.external_reply = SimpleNamespace(document=self.document)
        await bulk_create_events(self.update, self.context)
        self.document.get_file.assert_awaited_once()
        self.clashes.assert_awaited_once_with("2027-01-30")

    async def test_each_record_checked_and_skips_then_creates(self):
        self.file.download_as_bytearray.return_value = bytearray((HEADER + ROW * 2).encode())
        self.clashes.side_effect = [
            [{"description": "Other", "event_start": "2027-01-30 13:00:00"}], []
        ]
        await bulk_create_events(self.update, self.context)
        self.assertIn("1 clashing event(s)", self.message.reply_text.await_args.args[0])
        first = self.callback("skip")
        await confirm_bulk_event(self.update, self.context)
        self.create.assert_awaited_once_with(
            -10012345, "Meet", "2027-01-30 12:00:00", "2027-01-30 14:00:00"
        )
        self.assertEqual(self.clashes.await_count, 2)
        self.assertEqual(self.message.reply_text.await_count, 2)
        self.assertEqual(
            self.message.reply_text.await_args.args[0],
            "Import complete: 1 created, 1 skipped, 0 failed.",
        )
        self.update.callback_query.data = first
        await confirm_bulk_event(self.update, self.context)
        self.create.assert_awaited_once()

    async def test_events_without_clashes_are_created_without_prompts(self):
        self.file.download_as_bytearray.return_value = bytearray((HEADER + ROW * 2).encode())
        self.clashes.return_value = []
        await bulk_create_events(self.update, self.context)
        self.assertEqual(self.clashes.await_count, 2)
        self.assertEqual(self.create.await_count, 2)
        self.message.reply_text.assert_awaited_once_with(
            "Import complete: 2 created, 0 skipped, 0 failed."
        )

    async def test_confirming_clash_resumes_automatic_creation(self):
        self.file.download_as_bytearray.return_value = bytearray((HEADER + ROW * 2).encode())
        self.clashes.side_effect = [
            [{"description": "Other", "event_start": "2027-01-30 13:00:00"}], []
        ]
        await bulk_create_events(self.update, self.context)
        self.create.assert_not_awaited()
        self.callback("add")
        await confirm_bulk_event(self.update, self.context)
        self.assertEqual(self.create.await_count, 2)
        self.assertEqual(self.message.reply_text.await_count, 2)
        self.assertEqual(
            self.message.reply_text.await_args.args[0],
            "Import complete: 2 created, 0 skipped, 0 failed.",
        )

    async def test_api_failures_are_reported_and_next_record_continues(self):
        self.file.download_as_bytearray.return_value = bytearray((HEADER + ROW * 3).encode())
        self.clashes.side_effect = [httpx.ConnectError("offline"), [], []]
        self.create.side_effect = [httpx.ConnectError("offline"), {}]
        await bulk_create_events(self.update, self.context)
        self.message.reply_text.assert_awaited_once()
        summary = self.message.reply_text.await_args.args[0]
        self.assertIn("1 created, 0 skipped, 2 failed", summary)
        self.assertIn("Record 1: clash check failed", summary)
        self.assertIn("Record 2: creation failed", summary)
        self.assertIn("check before retrying", summary)

    async def test_rejects_bad_metadata_and_content_before_api_calls(self):
        cases = (
            ("bad_name", "events.txt"),
            ("bad_mime", "application/pdf"),
            ("missing_size", None),
            ("oversized", 256 * 1024 + 1),
            ("bad_content", bytearray((HEADER + ROW * 26).encode())),
            ("oversized_content", bytearray(b"x" * (256 * 1024 + 1))),
            ("bad_utf8", bytearray(b"\xff")),
        )
        for case, value in cases:
            with self.subTest(case=case):
                self.setUp()
                if case == "bad_name":
                    self.document.file_name = value
                elif case == "bad_mime":
                    self.document.mime_type = value
                elif case in ("missing_size", "oversized"):
                    self.document.file_size = value
                else:
                    self.file.download_as_bytearray.return_value = value
                await bulk_create_events(self.update, self.context)
                self.message.reply_text.assert_awaited_once()
                self.clashes.assert_not_awaited()
                self.create.assert_not_awaited()
                if case in ("bad_name", "bad_mime", "missing_size", "oversized"):
                    self.document.get_file.assert_not_awaited()

    async def test_admin_required_for_upload_and_confirmation(self):
        self.context.bot.get_chat_member.return_value.status = "member"
        await bulk_create_events(self.update, self.context)
        self.document.get_file.assert_not_awaited()
        self.context.bot.get_chat_member.return_value.status = "administrator"
        await bulk_create_events(self.update, self.context)
        self.callback("add")
        self.context.bot.get_chat_member.return_value.status = "member"
        await confirm_bulk_event(self.update, self.context)
        self.create.assert_not_awaited()

    async def test_confirmation_expiry_reports_interrupted_import(self):
        await bulk_create_events(self.update, self.context)
        data = self.callback("add")
        token = data.split(":")[2]
        self.context.user_data["bulk_event_confirmations"][token]["expires"] = 0
        await confirm_bulk_event(self.update, self.context)
        self.create.assert_not_awaited()
        self.assertIn("1 unprocessed", self.message.reply_text.await_args.args[0])

    async def test_confirmation_expiring_during_admin_check_is_not_used(self):
        await bulk_create_events(self.update, self.context)
        data = self.callback("add")
        token = data.split(":")[2]

        async def expire_during_check(*args):
            self.context.user_data["bulk_event_confirmations"][token]["expires"] = 0
            return SimpleNamespace(status="administrator")

        self.context.bot.get_chat_member.side_effect = expire_during_check
        await confirm_bulk_event(self.update, self.context)
        self.create.assert_not_awaited()
        self.assertIn("1 unprocessed", self.message.reply_text.await_args.args[0])

    async def test_wrong_chat_cannot_confirm(self):
        await bulk_create_events(self.update, self.context)
        self.callback("add")
        self.update.effective_chat.id = -10098765
        await confirm_bulk_event(self.update, self.context)
        self.create.assert_not_awaited()
        self.assertIn("unavailable", self.message.reply_text.await_args.args[0])
