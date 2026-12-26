from datetime import datetime
from html import escape
import os
import secrets
import time

import httpx
from telegram import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatMemberStatus, ChatType, InlineKeyboardButtonLimit
from telegram.error import TelegramError
from telegram.ext import ContextTypes
from bot.api_client import furmeetsApi


api = furmeetsApi()

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("" \
    "Beep boop, I am toasty your furmeents proot\n\n  " \
    "Use /events to view your events list :3\n" \
    "Use /assoc <association code> to associate.\n" \
    "Group admins: /createevent <start YYYY-MM-DD HH:MM:SS> | "
    "<end YYYY-MM-DD HH:MM:SS> | <description>\n"
    "Upload a CSV with /bulkcreateevents as its caption to create multiple events.\n"
    "Use /modifyevent to select a recent event.\n"
    "Use /removeevent to list or remove recent events." \
    "")

async def events(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        result = await api.getEvents(update.effective_chat.id)
        event_list = result.get("data", [])
        if not event_list:
            await update.effective_message.reply_text("Sowwie, No events found :(")
            return
        message = "Upcoming furmeets events:\n"
        for event in event_list:
            message += f"- {event['description']} on {event['event_start']} to {event['event_end']}\n"
        await update.effective_message.reply_text(message)
    except Exception as e:
        await update.effective_message.reply_text(f"Sowwie Error fetching events, API said: {e}")

async def associate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    chat = update.effective_chat
    user = update.effective_user
    if not message or not chat:
        return
    if chat.type == ChatType.CHANNEL and update.channel_post:
        pass
    elif chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) and user and not message.sender_chat:
        try:
            member = await context.bot.get_chat_member(chat.id, user.id)
        except TelegramError:
            await message.reply_text("Sowwie, I couldn't verify your administrator status.")
            return
        if member.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER):
            await message.reply_text("Sowwie, only administrators can associate this chat.")
            return
    else:
        await message.reply_text("Please use this command as an admin in a group or channel.")
        return

    if not context.args:
        await message.reply_text("Please use /assoc <association code>.")
        return
    try:
        code = context.args[0]
        result = await api.associate(code, chat.id)
        await message.reply_text(f"Successfuly associated chat {chat.title}, at {result['verified_at']} uwu")
    except Exception as e:
        await message.reply_text(f"Sowwie Error associating, API said: {e}")


async def channel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    parts = update.channel_post.text.split()
    command, _, target = parts[0][1:].partition("@")
    if target and target.lower() != context.bot.username.lower():
        return
    context.args = parts[1:]
    if command.lower() == "assoc":
        await associate(update, context)
    elif command.lower() == "events":
        await events(update, context)


async def is_event_admin(update: Update, context: ContextTypes.DEFAULT_TYPE, action: str):
    message = update.effective_message
    chat = update.effective_chat
    user = update.effective_user
    if not message or not chat:
        return
    if chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not user or message.sender_chat:
        await message.reply_text("Please use this command as an identified admin in the associated group.")
        return

    try:
        member = await context.bot.get_chat_member(chat.id, user.id)
    except TelegramError:
        await message.reply_text("Sowwie, I couldn't verify your administrator status.")
        return
    if member.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER):
        await message.reply_text(f"Sowwie, only group administrators can {action} events.")
        return False
    return True


def valid_event_dates(dates):
    try:
        return all(
            datetime.strptime(date, "%Y-%m-%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S") == date
            for date in dates
        )
    except ValueError:
        return False


async def submit_event(update, action, event_id, description, event_start, event_end):
    message = update.effective_message
    try:
        if action == "create":
            await api.createEvent(update.effective_chat.id, description, event_start, event_end)
        else:
            await api.modifyEvent(event_id, update.effective_chat.id, description, event_start, event_end)
    except httpx.HTTPError as error:
        verb = "creating" if action == "create" else "modifying"
        await message.reply_text(f"Sowwie, error {verb} event: {error}")
        return
    except ValueError:
        await message.reply_text("Sowwie, the API returned an invalid response.")
        return
    await message.reply_text(f"Event {'created' if action == 'create' else 'modified'} successfully!")


async def check_event_clashes(update, context, action, event_id, description, event_start, event_end):
    message = update.effective_message
    try:
        clashes = await api.getEventClashes(event_start[:10], event_id)
        if not isinstance(clashes, list) or any(
            not isinstance(event, dict)
            or not isinstance(event.get("description"), str)
            or not isinstance(event.get("event_start"), str)
            for event in clashes
        ):
            raise ValueError("Invalid clash response")
    except httpx.HTTPError as error:
        await message.reply_text(f"Sowwie, error checking event clashes: {error}")
        return
    except ValueError:
        await message.reply_text("Sowwie, the API returned an invalid response.")
        return

    if not clashes:
        await submit_event(update, action, event_id, description, event_start, event_end)
        return

    pending = context.user_data.setdefault("event_clash_confirmations", {})
    now = time.monotonic()
    for token, request in list(pending.items()):
        if request["expires"] <= now:
            del pending[token]
    token = secrets.token_urlsafe(12)
    pending[token] = {
        "chat_id": update.effective_chat.id,
        "user_id": update.effective_user.id,
        "action": action,
        "event_id": event_id,
        "description": description,
        "event_start": event_start,
        "event_end": event_end,
        "expires": now + 900,
    }
    details = "\n".join(
        f"- {event['event_start'][:40]}: {event['description'][:200]}"
        for event in clashes[:5]
    )
    remaining = len(clashes) - min(len(clashes), 5)
    if remaining:
        details += f"\n... and {remaining} more."
    await message.reply_text(
        f"Beep boop! Found {len(clashes)} clashing event(s) starting on {event_start[:10]}:\n{details}\n\n"
        f"Continue with event {'creation' if action == 'create' else 'modification'}, or cancel uwu?",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("Continue", callback_data=f"eventclash:continue:{token}"),
            InlineKeyboardButton("Cancel", callback_data=f"eventclash:cancel:{token}"),
        ]]),
    )


async def confirm_event_clash(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    parts = query.data.split(":")
    if len(parts) != 3 or parts[1] not in ("continue", "cancel"):
        await update.effective_message.reply_text("Sowwie, that confirmation is invalid.")
        return
    pending = context.user_data.get("event_clash_confirmations", {})
    request = pending.get(parts[2])
    if (not request or request["chat_id"] != update.effective_chat.id
            or request["user_id"] != update.effective_user.id):
        await update.effective_message.reply_text("This confirmation is unavailable. Send the command again.")
        return
    if request["expires"] <= time.monotonic():
        del pending[parts[2]]
        await update.effective_message.reply_text("This confirmation expired. Send the command again.")
        return
    if not await is_event_admin(update, context, request["action"]):
        return
    # Consume before any further await so the same confirmation cannot submit twice.
    request = pending.pop(parts[2], None)
    if request is None:
        await update.effective_message.reply_text("This confirmation is unavailable. Send the command again.")
        return
    if parts[1] == "cancel":
        await update.effective_message.reply_text("Event request cancelled.")
        return
    if request["action"] == "modify" and os.getenv("FURMEETS_MODIFYEVENT_ENABLED", "").lower() != "true":
        await update.effective_message.reply_text(
            "Event modification is disabled until the API's organisation check is enabled."
        )
        return
    await submit_event(
        update, request["action"], request["event_id"], request["description"],
        request["event_start"], request["event_end"],
    )


async def create_event(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_event_admin(update, context, "create"):
        return
    message = update.effective_message

    usage = (
        "Use /createevent <start YYYY-MM-DD HH:MM:SS> | "
        "<end YYYY-MM-DD HH:MM:SS> | <description>."
    )
    parts = message.text.split(maxsplit=1)
    fields = [field.strip() for field in parts[1].split("|", 2)] if len(parts) == 2 else []
    if len(fields) != 3 or not all(fields):
        await message.reply_text(usage)
        return
    if not valid_event_dates(fields[:2]):
        await message.reply_text(usage)
        return

    await check_event_clashes(update, context, "create", None, fields[2], fields[0], fields[1])


async def modify_event(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_event_admin(update, context, "modify"):
        return
    message = update.effective_message
    chat = update.effective_chat
    parts = message.text.split(maxsplit=1)
    if len(parts) == 1:
        try:
            events = await api.getRecentEvents(chat.id)
            if not isinstance(events, list) or any(
                not isinstance(event, dict)
                or not isinstance(event.get("id"), int)
                or isinstance(event["id"], bool)
                or event["id"] <= 0
                or not all(isinstance(event.get(key), str) and event[key] for key in
                           ("description", "event_start", "event_end"))
                for event in events
            ):
                raise ValueError("Invalid recent events response")
        except httpx.HTTPError as error:
            await message.reply_text(f"Sowwie, error fetching recent events: {error}")
            return
        except ValueError:
            await message.reply_text("Sowwie, the API returned an invalid response.")
            return
        if not events:
            await message.reply_text("Sowwie, no recent events found.")
            return
        keyboard = [
            [InlineKeyboardButton(
                f"{event['id']}: {event['description'][:50]}",
                callback_data=f"modifyevent:{event['id']}",
            )]
            for event in events[:5]
        ]
        await message.reply_text(
            "Select an event to get a command to copy and edit:",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
        return

    usage = (
        "Use /modifyevent <id> | <start YYYY-MM-DD HH:MM:SS> | "
        "<end YYYY-MM-DD HH:MM:SS> | <description>."
    )
    fields = [field.strip() for field in parts[1].split("|", 3)]
    if (len(fields) != 4 or not all(fields) or not fields[0].isascii()
            or not fields[0].isdigit() or int(fields[0]) <= 0
            or not valid_event_dates(fields[1:3])):
        await message.reply_text(usage)
        return
    if os.getenv("FURMEETS_MODIFYEVENT_ENABLED", "").lower() != "true":
        await message.reply_text(
            "Event modification is disabled until the API's organisation check is enabled."
        )
        return
    await check_event_clashes(
        update, context, "modify", int(fields[0]), fields[3], fields[1], fields[2]
    )


async def select_event_to_modify(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_event_admin(update, context, "modify"):
        return
    event_id = query.data.removeprefix("modifyevent:")
    if not event_id.isascii() or not event_id.isdigit() or int(event_id) <= 0:
        await update.effective_message.reply_text("Sowwie, that event selection is invalid.")
        return
    try:
        events = await api.getRecentEvents(update.effective_chat.id)
        if not isinstance(events, list):
            raise ValueError("Invalid recent events response")
        event = next((item for item in events if isinstance(item, dict)
                      and item.get("id") == int(event_id)), None)
        if event is None:
            await update.effective_message.reply_text(
                "That event is no longer in the recent list. Use /modifyevent again."
            )
            return
        if not all(isinstance(event.get(key), str) and event[key] for key in
                   ("description", "event_start", "event_end")):
            raise ValueError("Invalid recent event")
    except httpx.HTTPError as error:
        await update.effective_message.reply_text(f"Sowwie, error fetching recent events: {error}")
        return
    except ValueError:
        await update.effective_message.reply_text("Sowwie, the API returned an invalid response.")
        return
    command = (f"/modifyevent {event_id} | {event['event_start']} | "
               f"{event['event_end']} | {event['description']}")
    if len(command.encode("utf-16-le")) // 2 > 4000:
        await update.effective_message.reply_text("Sowwie, this event is too long to copy as a command.")
        return
    if len(command) > InlineKeyboardButtonLimit.MAX_COPY_TEXT:
        await update.effective_message.reply_text(
            "This command exceeds Telegram's 256-character copy button limit. "
            f"Copy and edit it manually:\n<code>{escape(command)}</code>",
            parse_mode="HTML",
        )
        return
    await update.effective_message.reply_text(
        f"Copy and edit this command:\n<code>{escape(command)}</code>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("Copy command", copy_text=CopyTextButton(command))
        ]]),
    )


async def remove_event(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await is_event_admin(update, context, "remove"):
        return
    message = update.effective_message
    chat = update.effective_chat
    parts = message.text.split()
    if len(parts) == 1:
        try:
            recent = await api.getRecentEvents(chat.id)
            if not isinstance(recent, list) or any(
                not isinstance(event, dict)
                or not isinstance(event.get("id"), int)
                or isinstance(event["id"], bool)
                or event["id"] <= 0
                or not isinstance(event.get("description"), str)
                or not event["description"]
                for event in recent
            ):
                raise ValueError("Invalid recent events response")
        except httpx.HTTPError as error:
            await message.reply_text(f"Sowwie, error fetching recent events: {error}")
            return
        except ValueError:
            await message.reply_text("Sowwie, the API returned an invalid response.")
            return
        if not recent:
            await message.reply_text("Sowwie, no recent events found.")
            return
        keyboard = [
            [InlineKeyboardButton(
                f"{event['id']}: {event['description'][:50]}",
                callback_data=f"removeevent:{event['id']}",
            )]
            for event in recent[:5]
        ]
        await message.reply_text(
            "Select an event to get a command to copy and send:",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
        return

    if (len(parts) != 2 or not parts[1].isascii() or not parts[1].isdigit()
            or int(parts[1]) <= 0):
        await message.reply_text("Use /removeevent <id> with a positive event ID.")
        return
    try:
        await api.deleteEvent(int(parts[1]), chat.id)
    except httpx.HTTPError as error:
        await message.reply_text(f"Sowwie, error removing event: {error}")
        return
    await message.reply_text("Event removed successfully!")


async def select_event_to_remove(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not await is_event_admin(update, context, "remove"):
        return
    event_id = query.data.removeprefix("removeevent:")
    if not event_id.isascii() or not event_id.isdigit() or int(event_id) <= 0:
        await update.effective_message.reply_text("Sowwie, that event selection is invalid.")
        return
    try:
        recent = await api.getRecentEvents(update.effective_chat.id)
        if not isinstance(recent, list):
            raise ValueError("Invalid recent events response")
        if not any(
            isinstance(event, dict)
            and isinstance(event.get("id"), int)
            and not isinstance(event["id"], bool)
            and event["id"] == int(event_id)
            for event in recent
        ):
            await update.effective_message.reply_text(
                "That event is no longer in the recent list. Use /removeevent again."
            )
            return
    except httpx.HTTPError as error:
        await update.effective_message.reply_text(f"Sowwie, error fetching recent events: {error}")
        return
    except ValueError:
        await update.effective_message.reply_text("Sowwie, the API returned an invalid response.")
        return
    command = f"/removeevent {event_id}"
    await update.effective_message.reply_text(
        f"Copy and send this command to remove the event:\n<code>{command}</code>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("Copy command", copy_text=CopyTextButton(command))
        ]]),
    )