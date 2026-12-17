import os
from dotenv import load_dotenv
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
)

from bot.handlers import start, events, api

load_dotenv()

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

async def post_shutdown(application):
    await api.close()

def main():
    application = (
        ApplicationBuilder()
        .token(TOKEN)
        .post_shutdown(post_shutdown)
        .build()
    )

    application.add_handler(
        CommandHandler("start", start)
    )

    application.add_handler(
        CommandHandler("events", events)
    )

    print("Toasty is making toast...")
    application.run_polling()

if __name__ == "__main__":
    main()