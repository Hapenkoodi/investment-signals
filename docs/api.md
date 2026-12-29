# Import API

Another system can send trades, dividends, and euro prices to this app. The sender changes its data to one format, so the app does not have to know the sender.

For one file by hand, the import on the Transactions page is easier. The API is for a program that sends data again and again.

## Start

The API is off until you make a key. Give each system a key of its own:

```bash
uv run investment-signals api add bookkeeping --trades --prices
```

The key is shown once. Then try it:

```bash
export INVESTMENT_SIGNALS_KEY=...
curl http://127.0.0.1:8000/api/v1/status -H "Authorization: Bearer $INVESTMENT_SIGNALS_KEY"
```

`investment-signals api list` shows the systems, and `api remove` with a name stops a key at once.

## Calls

| Call | What it does |
| --- | --- |
| `GET /api/v1/status` | Tells the name of the key and what it may send. |
| `POST /api/v1/trades` | Saves buys, sales, and dividends. |
| `POST /api/v1/prices` | Saves the euro price of a security you own, for example a fund that Yahoo Finance does not have. |

The fields are on the API page of the dashboard, linked from Settings, and in the [public demo](https://hapenkoodi.github.io/investment-signals/api.html). The description for programs is in [OpenAPI format](https://hapenkoodi.github.io/investment-signals/openapi.json). Both are made from the code.

```bash
curl "http://127.0.0.1:8000/api/v1/trades?dry_run=true" \
  -H "Authorization: Bearer $INVESTMENT_SIGNALS_KEY" \
  -H "Content-Type: application/json" \
  -d '{"trades": [{"id": "2026-0001", "date": "2026-01-15", "ticker": "AURA.EX",
       "action": "buy", "quantity": "10", "unit_price": "12.50"}]}'
```

```json
{"dry_run": true, "saved": 1, "unchanged": 0, "warnings": []}
```

With `dry_run=true` nothing is saved, and `saved` tells what would be. [`examples/api/send_trades.py`](../examples/api/send_trades.py) does the same for a CSV file.

## Rules

- **All or nothing.** If one row is wrong, nothing is saved. Every wrong row is listed with its number, field, and reason.
- **Sending again is safe.** `id` is the sender's own id of a trade. A trade with the same id and values is counted as unchanged. The same id with other values is refused.
- **Two senders.** If a trade looks the same as one from elsewhere, it is saved and the answer warns about it.
- **Trades have to match.** A sale of more shares than were bought is refused, because the tax could not be calculated.
- **Trades of one day** are sold and bought in the order in which they were sent.
- **Trades do not change the holdings.** `investment-signals reconcile` shows the differences, and you correct them on the Holdings page.
- **Prices.** Only the newest price of a security is kept, and an older one changes nothing. A market price, when there is one, is used before a price that was sent.
- **An ISIN** can be given instead of a ticker, when a holding has it.
- **A full Nordnet history** replaces all trades, also those that came through the API. The ids go with them, so the sender can send its trades again.

## Errors

```json
{"error": "Nothing was saved. Correct the rows and send them again.",
 "errors": [{"row": 2, "field": "quantity", "message": "Input should be greater than or equal to 0"}]}
```

Rows are counted from 1, and 0 means the whole request.

| Code | Reason |
| --- | --- |
| 401 | The key is missing or wrong. |
| 403 | The key may not send this. |
| 404 | The API is off, or the address is wrong. |
| 409 | A saved file on the server cannot be read. |
| 411, 413 | The length is missing, or the request is larger than 1 MB. |
| 422 | A row is wrong. A request can have 1,000 rows. |
| 429 | More than 60 requests in a minute. |

## Security

- The address is plain `http`. Send from the same machine, or over a VPN such as Tailscale. Do not open the port to the internet.
- Anyone with the key can add trades and prices until you remove it. Keep it in the sender's environment, not in its code.
- What has arrived is on the API page: the time, the system, and the number of rows.
