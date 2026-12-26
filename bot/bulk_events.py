import csv
import io
import secrets
import time

import httpx
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from bot.handlers import api, is_event_admin, valid_event_dates


MAX_FILE_SIZE = 256 * 1024
MAX_EVENTS = 25
HEADERS = ["description", "event_start", "event_end"]


def parse_events(data):
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    if next(reader, None) != HEADERS:
        raise ValueError("CSV headers must be exactly: description,event_start,event_end.")
    events = []
    for row in reader:
        if len(events) == MAX_EVENTS:
            raise ValueError("CSV files may contain at most 25 events.")
        if len(row) != 3 or not all(field.strip() for field in row):
            raise ValueError(f"CSV record {len(events) + 1} must have three non-empty fields.")
        description, event_start, event_end = (field.strip() for field in row)
        if not valid_event_dates((event_start, event_end)):
            raise ValueError(f"CSV record {len(events) + 1} has an invalid date.")
        events.append((description, event_start, event_end))
    if not events:
        raise ValueError("CSV files must contain at least one event.")
    return events


def import_summary(state, interrupted=False):
    remaining = len(state["events"]) - state["index"]
    title = "Import interrupted" if interrupted else "Import complete"
    summary = (
        f"{title}: {state['created']} created, {state['skipped']} skipped, "
        f"{len(state['failures'])} failed"
    )
    if interrupted:
        summary += f", {remaining} unprocessed"
    summary += "."
    if state["failures"]:
        summary += "\n" + "\n".join(state["failures"])
    return summary


async def bulk_create_events(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    if message.document and message.caption:
        command = message.caption.split(maxsplit=1)[0]
        _, _, target = command.partition("@")
        if target and target.lower() != context.bot.username.lower():
            return
    if not await is_event_admin(update, context, "create"):
        return
    reply = message.reply_to_message
    external_reply = message.external_reply
    document = (
        message.document
        or (reply.document if reply else None)
        or (external_reply.document if external_reply else None)
    )
    if document is None:
        await message.reply_text(
            "Telegram did not provide a document in that reply. "
            "Upload a CSV with /bulkcreateevents as its caption, or reply to a CSV document."
        )
        return
    if (not document.file_name or not document.file_name.lower().endswith(".csv")
            or document.mime_type != "text/csv"):
        await message.reply_text("Please upload a .csv file with MIME type text/csv.")
        return
    if document.file_size is None or document.file_size > MAX_FILE_SIZE:
        await message.reply_text("CSV file size must be known and no more than 256 KiB.")
        return
    try:
        file = await document.get_file()
        data = await file.download_as_bytearray()
        if len(data) > MAX_FILE_SIZE:
            raise ValueError("CSV file size must be no more than 256 KiB.")
        events = parse_events(data)
    except TelegramError as error:
        await message.reply_text(f"Sowwie, error downloading CSV: {error}")
        return
    except (UnicodeDecodeError, csv.Error):
        await message.reply_text("Sowwie, the file is not valid UTF-8 CSV.")
        return
    except ValueError as error:
        await message.reply_text(str(error))
        return

    pending = context.user_data.setdefault("bulk_event_confirmations", {})
    now = time.monotonic()
    for token, state in list(pending.items()):
        if state["expires"] <= now:
            del pending[token]
    state = {
        "chat_id": update.effective_chat.id,
        "user_id": update.effective_user.id,
        "events": events,
        "index": 0,
        "created": 0,
        "skipped": 0,
        "failures": [],
    }
    await prompt_next_event(update, context, state)


async def create_bulk_event(state):
    index = state["index"]
    description, event_start, event_end = state["events"][index]
    try:
        await api.createEvent(state["chat_id"], description, event_start, event_end)
        state["created"] += 1
    except (httpx.HTTPError, ValueError) as error:
        state["failures"].append(
            f"Record {index + 1}: creation failed ({str(error)[:70]}); check before retrying."
        )


async def prompt_next_event(update, context, state):
    message = update.effective_message
    while state["index"] < len(state["events"]):
        index = state["index"]
        description, event_start, event_end = state["events"][index]
        try:
            clashes = await api.getEventClashes(event_start[:10])
            if not isinstance(clashes, list) or any(
                not isinstance(event, dict)
                or not isinstance(event.get("description"), str)
                or not isinstance(event.get("event_start"), str)
                for event in clashes
            ):
                raise ValueError("Invalid clash response")
        except httpx.HTTPError as error:
            state["failures"].append(f"Record {index + 1}: clash check failed ({str(error)[:70]}).")
            state["index"] += 1
            continue
        except ValueError:
            state["failures"].append(f"Record {index + 1}: invalid clash response.")
            state["index"] += 1
            continue

        if not clashes:
            await create_bulk_event(state)
            state["index"] += 1
            continue

        details = "\n".join(
            f"- {event['event_start'][:40]}: {event['description'][:200]}"
            for event in clashes[:5]
        )
        if len(clashes) > 5:
            details += f"\n... and {len(clashes) - 5} more."
        token = secrets.token_urlsafe(12)
        state["expires"] = time.monotonic() + 900
        pending = context.user_data.setdefault("bulk_event_confirmations", {})
        pending[token] = state
        clash_text = f"{len(clashes)} clashing event(s) found."
        if details:
            clash_text += f"\n{details}"
        try:
            await message.reply_text(
                f"Event {index + 1} of {len(state['events'])}: {description[:500]}\n"
                f"{event_start} to {event_end}\n{clash_text}\n\nAdd or skip this event?",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("Add event", callback_data=f"bulkcreate:add:{token}"),
                    InlineKeyboardButton("Skip event", callback_data=f"bulkcreate:skip:{token}"),
                ]]),
            )
        except TelegramError:
            pending.pop(token, None)
            raise
        return
    await message.reply_text(import_summary(state))


async def confirm_bulk_event(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    parts = query.data.split(":")
    if len(parts) != 3 or parts[1] not in ("add", "skip"):
        await update.effective_message.reply_text("Sowwie, that confirmation is invalid.")
        return
    pending = context.user_data.get("bulk_event_confirmations", {})
    state = pending.get(parts[2])
    if (not state or state["chat_id"] != update.effective_chat.id
            or state["user_id"] != update.effective_user.id):
        await update.effective_message.reply_text("This confirmation is unavailable.")
        return
    if state["expires"] <= time.monotonic():
        del pending[parts[2]]
        await update.effective_message.reply_text(import_summary(state, interrupted=True))
        return
    if not await is_event_admin(update, context, "create"):
        return
    state = pending.pop(parts[2], None)
    if state is None:
        await update.effective_message.reply_text("This confirmation is unavailable.")
        return
    if state["expires"] <= time.monotonic():
        await update.effective_message.reply_text(import_summary(state, interrupted=True))
        return

    if parts[1] == "skip":
        state["skipped"] += 1
    else:
        await create_bulk_event(state)
    state["index"] += 1
    await prompt_next_event(update, context, state)
