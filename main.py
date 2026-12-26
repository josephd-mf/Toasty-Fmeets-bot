import os
from dotenv import load_dotenv
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    filters,
)

from bot.handlers import (
    start, events, api, associate, create_event, channel_command,
    modify_event, select_event_to_modify, remove_event, select_event_to_remove,
    confirm_event_clash,
)
from bot.bulk_events import bulk_create_events, confirm_bulk_event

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

    application.add_handler(
        CommandHandler("assoc", associate)
    )

    application.add_handler(
        CommandHandler("createevent", create_event)
    )

    application.add_handler(
        CommandHandler("bulkcreateevents", bulk_create_events)
    )

    application.add_handler(
        CommandHandler("modifyevent", modify_event)
    )

    application.add_handler(
        CommandHandler("removeevent", remove_event)
    )

    application.add_handler(
        CallbackQueryHandler(select_event_to_modify, pattern=r"^modifyevent:")
    )

    application.add_handler(
        CallbackQueryHandler(select_event_to_remove, pattern=r"^removeevent:")
    )

    application.add_handler(
        CallbackQueryHandler(confirm_event_clash, pattern=r"^eventclash:")
    )

    application.add_handler(
        CallbackQueryHandler(confirm_bulk_event, pattern=r"^bulkcreate:")
    )

    application.add_handler(
        MessageHandler(
            filters.UpdateType.CHANNEL_POST
            & filters.Regex(r"(?i)^/(?:assoc|events)(?:@\w+)?(?:\s|$)"),
            channel_command,
        )
    )

    application.add_handler(
        MessageHandler(
            filters.UpdateType.MESSAGE
            & filters.Document.ALL
            & filters.CaptionRegex(r"(?i)^/bulkcreateevents(?:@\w+)?(?:\s|$)"),
            bulk_create_events,
        )
    )

    print("Toasty is making toast...")
    application.run_polling()

if __name__ == "__main__":
    main()