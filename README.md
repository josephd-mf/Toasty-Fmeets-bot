# Toasty-Fmeets-bot
Telegram bot for fmeets.io

- Group administrators and owners can associate their group with
  `/assoc <association code>`. Channel administrators can post the same
  command in their channel; the code will be visible to channel subscribers.
- `/events` sends the current Telegram chat ID as the `external_id` query
  parameter to `GET /events`. The API must use it to filter by the owning
  organisation.
