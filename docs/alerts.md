# Price and risk alerts to a phone

`investment-signals alerts` checks the limits you have set on the Alerts page and prints a short message when a new one is crossed. When nothing is new it prints nothing. As with the [weekly message](weekly.md), the app has no scheduler and no chat connection of its own. A scheduler you already have runs the command and sends what it prints.

```text
Portfolio alerts 2026-12-11

- Saga Retail: the target price is reached. Price 21.40 EUR on 2026-12-11.
- Atlas Devices: the fall from the twelve-month high is at or above its limit. It is 29.6% below the high on 2026-12-11.

One sentence from the model, without figures.

See the figures: http://192.0.2.10:8000/alerts

Not financial advice.
```

- There are three kinds of limits: the weight of a holding, its fall from the highest close of the last twelve months, and the target price of a watchlist name. Without any limit the command does nothing.
- The message names the security and gives the market price or the fall. Your limits, target prices, weights, and amounts are not in it. That a name is there can still tell that you own it or follow it.
- A crossed limit is told once. It is told again after the figure has moved clearly back and crossed the limit again, or when you change the limit.
- With live prices the command fetches them first. A figure with no price, or with a price more than seven days old, is not checked. The message says so once.
- The sentence of the model comes only with the Poe provider, and only when a limit is crossed. It follows the point cap. The alert is sent without it when the model does not answer.
- When the check fails, the command prints a message that says so and exits with code 1.

## Telegram through OpenClaw

First look at what is crossed now. This sends nothing and remembers nothing:

```bash
uv run investment-signals alerts --all
```

Then create the job. Replace the path and the chat id. Your own numeric Telegram user id sends the message to your private chat with the bot. Do not use the id of a group.

```bash
openclaw automations create "0 19 * * 1-5" \
  --tz Europe/Helsinki \
  --name "Portfolio alerts" \
  --command 'uv run --quiet investment-signals alerts 2>data/private/alerts.log || true' \
  --command-cwd /path/to/investment-signals \
  --timeout-seconds 600 \
  --announce --channel telegram --to "123456789"
```

`0 19 * * 1-5` is every weekday at 19:00, after the exchanges in Helsinki and Stockholm have closed. New York is still open then, so a price from there is the latest one of that day.

Keep `2>data/private/alerts.log`. OpenClaw sends the error stream when there is no other output, and on most days there is none. The file has the reason when a check fails.

[docs/weekly.md](weekly.md) shows how to list, try, and remove a job.

## Limits of the whole portfolio

The Alerts page also has limits for the largest holding, country, and sector. They are saved under `portfolio` in `alerts.yaml` and become gauges on the Portfolio page. The command does not check them, so no message tells about them. A gauge says that it is not certain when a holding has no price, or when the part without a country or sector is large enough to cross the limit.
