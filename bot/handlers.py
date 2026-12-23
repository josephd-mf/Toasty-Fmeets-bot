from datetime import datetime

import httpx
from telegram import Update
from telegram.constants import ChatMemberStatus, ChatType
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
    "<end YYYY-MM-DD HH:MM:SS> | <description>" \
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


async def create_event(update: Update, context: ContextTypes.DEFAULT_TYPE):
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
        await message.reply_text("Sowwie, only group administrators can create events.")
        return

    usage = (
        "Use /createevent <start YYYY-MM-DD HH:MM:SS> | "
        "<end YYYY-MM-DD HH:MM:SS> | <description>."
    )
    parts = message.text.split(maxsplit=1)
    fields = [field.strip() for field in parts[1].split("|", 2)] if len(parts) == 2 else []
    if len(fields) != 3 or not all(fields):
        await message.reply_text(usage)
        return
    try:
        for date in fields[:2]:
            if datetime.strptime(date, "%Y-%m-%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S") != date:
                raise ValueError("Invalid date format")
    except ValueError:
        await message.reply_text(usage)
        return

    try:
        await api.createEvent(chat.id, fields[2], fields[0], fields[1])
    except httpx.HTTPError as error:
        await message.reply_text(f"Sowwie, error creating event: {error}")
        return
    except ValueError:
        await message.reply_text("Sowwie, the API returned an invalid response.")
        return
    await message.reply_text("Event created successfully!")