# Toasty Fmeets Bot

Toasty is a Telegram bot for associating chats with fmeets.io organisations and
managing events.

## Getting started

1. Add the bot to your Telegram group or channel. For channels, add it as an
   administrator with permission to post messages.
2. Obtain an association code for your organisation.
3. As a group or channel administrator, send:

   ```text
   /assoc <association code>
   ```

   In a group, the bot checks that you are an administrator or owner. Anonymous
   group administrators must send the command as themselves.

   **Channel posts are visible to subscribers**, including the association code.

## Commands

### `/start`

Display the bot's help message in a private chat or group.

### `/assoc <association code>`

Associate the current group or channel with an organisation. Only group
administrators or owners can run this command in groups; in channels, send it as
a channel post.

### `/events`

List events for the organisation associated with the current chat. The bot sends
the chat ID as the `external_id` query parameter to `GET /events`; the API must
use that parameter to filter the results.

### `/createevent`

Create an event from an associated group or supergroup. The sender must be an
identified group administrator or owner; anonymous admin messages and channel
posts are not supported.

```text
/createevent <start YYYY-MM-DD HH:MM:SS> | <end YYYY-MM-DD HH:MM:SS> | <description>
```

For example:

```text
/createevent 2027-01-30 12:00:00 | 2027-01-30 14:00:00 | Community meetup
```

Both dates must use the exact format shown, including seconds. The description
must not be empty. Before creating or modifying an event, the bot checks for
events across organisations starting on the same calendar date. If there are
matches, the initiating administrator can continue or cancel using the buttons.
Confirmations expire after 15 minutes or a bot restart; to change the date,
cancel and send an updated command. Clash checking is advisory, uses the start
date only, and does not prevent other events being created in the meantime.

### `/bulkcreateevents`

In an associated group or supergroup, an identified administrator or owner can
upload a CSV document with `/bulkcreateevents` as its caption, or reply to an
uploaded CSV document with `/bulkcreateevents`. If Telegram does not provide the
document in the reply, upload it with the command as its caption instead. If the
bot does not receive captioned documents, check its group privacy settings.

The filename must end in `.csv`, its MIME type must be `text/csv`, and it must
be UTF-8 and at most 256 KiB. It must contain 1–25 events and exactly these
headers in order:

```csv
description,event_start,event_end
Community meetup,2027-01-30 12:00:00,2027-01-30 14:00:00
```

Dates use the same format as `/createevent`. The entire file is validated
before importing. The bot checks each event for clashes and automatically
creates it if there are none. When a clash is found, the initiating administrator
can add or skip that event. Clash checks use the same advisory date-only logic as
`/createevent`. The final summary reports created, skipped and failed records.
Individual API failures do not roll back earlier creations; check whether a
failed creation succeeded before retrying.

Each confirmation expires after 15 minutes. A bot restart interrupts the import;
check the events already created before starting another import.

### `/modifyevent`

In an associated group or supergroup, identified administrators and owners can
send `/modifyevent` to select one of the five most recently created events.
Tap an event to receive a command and a clipboard button, then edit and send it.
For commands longer than 256 characters, copy the displayed text manually:

```text
/modifyevent <id> | <start YYYY-MM-DD HH:MM:SS> | <end YYYY-MM-DD HH:MM:SS> | <description>
```

The bot requests `GET /events/recent` with the chat's `external_id` and sends
`PUT /events/{id}` with the same Telegram source, external ID and event fields
as event creation.

### `/removeevent`

In an associated group or supergroup, identified administrators and owners can
send `/removeevent` to select one of the five most recently created events.
Tap an event to receive a command and clipboard button, then copy and send the
command to delete it. You can also send the command directly:

```text
/removeevent <id>
```

Deletion is immediate. The bot sends `DELETE /events/{id}` with the Telegram
source and chat ID. The API must verify that the event belongs to the
organisation associated with the active, verified channel. Channel identifiers
do not authenticate API callers; the API must not be exposed to untrusted clients.

## Running the bot

Install the dependencies in a Python virtual environment and configure a
Telegram bot token, fmeets API base URL, and fmeets API key:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Create a `.env` file in the project directory:

```text
TELEGRAM_BOT_TOKEN=your-telegram-bot-token
FURMEETS_API_URL=https://your-api.example
FURMEETS_API_KEY=your-fmeets-api-key
```

The bot sends the API key as an `Authorization: Bearer` header on fmeets API
requests. If the key is missing, it logs a warning and sends requests without
authentication. Keep both credentials private and use HTTPS for the API URL.
Start the bot with:

```powershell
python main.py
```
