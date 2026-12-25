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
as event creation. **Before enabling this command, the API must verify that the
event belongs to the organisation associated with that external ID.** The
currently published Swagger specification does not document such a check. Once
that API protection is deployed, set `FURMEETS_MODIFYEVENT_ENABLED=true` in
`.env` and restart the bot. Event updates are disabled by default; listing
recent events remains available.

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
Telegram bot token and the fmeets API base URL:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Create a `.env` file in the project directory:

```text
TELEGRAM_BOT_TOKEN=your-telegram-bot-token
FURMEETS_API_URL=https://your-api.example
```

Keep the token private. Start the bot with:

```powershell
python main.py
```
