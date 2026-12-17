from telegram import Update
from telegram.ext import ContextTypes
from bot.api_client import furmeetsApi


api = furmeetsApi()

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("" \
    "Beep boop, I am toasty your furmeents proot\n\n  " \
    "Use /events to view your events list :3" \
    "")

async def events(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        result = await api.getEvents()
        event_list = result.get("data", [])
        if not event_list:
            await update.message.reply_text("Sowwie, No events found :(")
            return
        message = "Upcoming furmeets events:\n"
        for event in event_list:
            message += f"- {event['description']} on {event['event_start']} to {event['event_end']}\n"
        await update.message.reply_text(message)
    except Exception as e:
        await update.message.reply_text(f"Sowwie Error fetching events, API said: {e}")