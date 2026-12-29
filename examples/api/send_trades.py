"""Send the trades of a CSV file to the import API. Needs only Python.

    export INVESTMENT_SIGNALS_KEY=...   # from: investment-signals api add NAME --trades
    python send_trades.py trades.csv          # checks the rows, saves nothing
    python send_trades.py trades.csv --save   # saves them

The columns of the file are the fields of the API. An empty cell is left out.
Change ``read_rows`` to read another system instead.
"""

import argparse
import csv
import json
import os
import sys
import urllib.error
import urllib.request

ROWS_AT_ONCE = 1000


def read_rows(path: str) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as file:
        return [{name: cell for name, cell in row.items() if cell} for row in csv.DictReader(file)]


def send(url: str, key: str, rows: list[dict[str, str]], *, save: bool) -> dict[str, object]:
    request = urllib.request.Request(
        f"{url}/api/v1/trades?dry_run={'false' if save else 'true'}",
        data=json.dumps({"trades": rows}).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.load(answer)


def main() -> int:
    parser = argparse.ArgumentParser(description="Send trades to Investment Signals.")
    parser.add_argument("file")
    parser.add_argument("--save", action="store_true", help="Save. Without it, only check.")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    options = parser.parse_args()
    key = os.environ.get("INVESTMENT_SIGNALS_KEY", "")
    rows = read_rows(options.file)
    for start in range(0, len(rows), ROWS_AT_ONCE):
        try:
            result = send(options.url, key, rows[start : start + ROWS_AT_ONCE], save=options.save)
        except urllib.error.HTTPError as exc:
            problem = json.load(exc)
            print(problem["error"], file=sys.stderr)
            for item in problem["errors"]:
                place = f"row {start + item['row']} {item['field']}".strip()
                print(f"  {place}: {item['message']}", file=sys.stderr)
            return 1
        print(f"{'Saved' if options.save else 'Would save'}: {result['saved']}")
        print(f"Unchanged: {result['unchanged']}")
        for item in result["warnings"]:
            print(f"  row {start + item['row']}: {item['message']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
