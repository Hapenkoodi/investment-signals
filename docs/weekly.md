# Weekly message to a phone

`investment-signals weekly` writes one brief of your own portfolio and prints a short message about it. The app has no scheduler and no chat connection of its own. A scheduler you already have runs the command and sends what it prints, so the app never sees a bot token.

```text
Weekly brief 2026-12-11

A headline from the model

Up to three sentences from the model.

Alerts: 3 warnings, 2 to watch.

Dates in the next 7 days:
- 2026-12-18 Atlas Devices: Ex-dividend date

Read the brief: http://192.0.2.10:8000/runs/0123456789ab

Not financial advice.
```

- The message has no amounts, weights, or returns. It can name companies you own.
- The brief itself is saved like any other and is on the Runs page. The dashboard does not have to be running when it is written.
- The command follows the choices on the Settings page: the provider, the Poe model and point cap, the market source, and the rest.
- When a Poe brief of the same portfolio is already written that day, that one is sent and no points are spent.
- When no brief is written, the command prints a message that says so and exits with code 1.
- The link is there only when the address of the dashboard is saved in Settings. A phone reaches it only when the dashboard is running and listens on your home network. That needs a password: see [Use it from another device](../README.md#use-it-from-another-device).

## Telegram through OpenClaw

[OpenClaw](https://docs.openclaw.ai/) can run a command on a schedule and send its output to a chat, without a model turn. Its Telegram channel must already work.

First look at the message in the checkout. This writes a brief, and sends nothing:

```bash
uv run investment-signals weekly
```

Then create the job. Replace the path and the chat id. Your own numeric Telegram user id sends the message to your private chat with the bot. Do not use the id of a group.

```bash
openclaw automations create "0 18 * * 0" \
  --tz Europe/Helsinki \
  --name "Weekly portfolio brief" \
  --command 'uv run --quiet investment-signals weekly 2>data/private/weekly.log || true' \
  --command-cwd /path/to/investment-signals \
  --timeout-seconds 1200 \
  --announce --channel telegram --to "123456789"
```

`0 18 * * 0` is Sunday at 18:00. Two parts of the command matter:

- `2>data/private/weekly.log` keeps warnings out of the message. OpenClaw sends the error stream too when there is any. The file has the reason when a run fails.
- `|| true` delivers the message of a failed run at once. By default OpenClaw reports a failed command only after two failures in a row, which would be two weeks.

Try it, and look at the result:

```bash
openclaw automations list
openclaw automations run <job-id> --wait --wait-timeout 20m
openclaw automations runs <job-id> --limit 5
```

`openclaw automations remove <job-id>` ends the messages.

OpenClaw gives the command its own environment. A `POE_API_KEY` set there wins over the one in `.env`.

## Another scheduler

Any scheduler that can send the output of a command works the same way, such as a systemd timer or cron with a mail command. Run it in the checkout, so that `.env` and `data/private/` are found.
