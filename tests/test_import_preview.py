"""Dashboard import preview uses the fictional Nordnet export and writes only after confirm."""

import shutil
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from fi_tax import load_transactions
from investment_signals.plugins.investing.import_preview import preview_upload, reminder_due
from investment_signals.plugins.investing.imports import import_nordnet_export
from investment_signals.web.app import create_app
from investment_signals.web.paths import WebPaths

ROOT = Path(__file__).resolve().parents[1]
EXPORT = ROOT / "examples" / "imports" / "nordnet_fi_export.csv"


def _paths(tmp_path: Path) -> WebPaths:
    shutil.copy(ROOT / "examples" / "portfolio.yaml", tmp_path / "portfolio.yaml")
    shutil.copy(ROOT / "examples" / "transactions.csv", tmp_path / "transactions.csv")
    return WebPaths(
        portfolio_path=tmp_path / "portfolio.yaml",
        transactions_path=tmp_path / "transactions.csv",
        db_path=tmp_path / "signals.db",
        market_dir=ROOT / "examples" / "market",
        news_dir=ROOT / "examples" / "news",
        reports_dir=ROOT / "examples" / "reports",
        example_portfolio=ROOT / "examples" / "portfolio.yaml",
        example_transactions=ROOT / "examples" / "transactions.csv",
        watchlist_path=tmp_path / "watchlist.yaml",
        settings_path=tmp_path / "settings.yaml",
        example_watchlist=ROOT / "examples" / "watchlist.yaml",
    )


def _token(client: TestClient) -> str:
    home = client.get("/")
    return home.text.split('name="csrf-token" content="', 1)[1].split('"', 1)[0]


def test_preview_lists_new_rows_and_does_not_write(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    before = paths.transactions_path.read_bytes()
    preview = preview_upload(
        EXPORT.read_bytes(),
        source="nordnet",
        portfolio_path=paths.portfolio_path,
        transactions_path=paths.transactions_path,
    )
    assert preview.kind == "nordnet-export"
    assert preview.rows
    assert preview.needs_replace
    assert paths.transactions_path.read_bytes() == before


def test_a_changed_price_is_listed_before_replace(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    import_nordnet_export(
        EXPORT.read_bytes(),
        paths.portfolio_path,
        paths.transactions_path,
        replace=True,
    )
    rows = load_transactions(paths.transactions_path)
    sale = next(item for item in rows if item.action == "sell" and item.unit_price == 20)
    text = paths.transactions_path.read_text(encoding="utf-8")
    old = f"{sale.trade_date.isoformat()},{sale.account},{sale.ticker},sell,{sale.quantity},20"
    new = f"{sale.trade_date.isoformat()},{sale.account},{sale.ticker},sell,{sale.quantity},19"
    assert old in text
    paths.transactions_path.write_text(text.replace(old, new, 1), encoding="utf-8")
    preview = preview_upload(
        EXPORT.read_bytes(),
        source="nordnet",
        portfolio_path=paths.portfolio_path,
        transactions_path=paths.transactions_path,
    )
    assert preview.needs_replace
    assert preview.changed_count >= 1
    assert any(row.kind == "changed" and "price" in row.detail for row in preview.rows)


def test_the_dashboard_preview_saves_only_after_confirm(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    client = TestClient(create_app(paths))
    token = _token(client)
    assert 'href="/transactions#import-drop"' in client.get("/").text
    assert "Import a Nordnet export" in client.get("/transactions").text
    preview = client.post(
        "/import/preview",
        data={"csrf": token, "source": "auto", "transfer_cost": "none"},
        files={"file": ("export.csv", EXPORT.read_bytes(), "text/csv")},
    )
    assert preview.status_code == 200
    assert "new," in preview.text
    before = paths.transactions_path.read_text(encoding="utf-8")
    pending = preview.text.split('name="pending" value="', 1)[1].split('"', 1)[0]
    saved = client.post(
        "/import/confirm",
        data={"csrf": token, "pending": pending, "replace": "true"},
        follow_redirects=True,
    )
    assert saved.status_code == 200
    assert "Imported " in saved.text
    assert paths.transactions_path.read_text(encoding="utf-8") != before
    assert load_transactions(paths.transactions_path)


def test_replace_is_required_when_trades_already_exist(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    client = TestClient(create_app(paths))
    token = _token(client)
    raw = EXPORT.read_bytes()
    before = paths.transactions_path.read_text(encoding="utf-8")
    again = client.post(
        "/import/preview",
        data={"csrf": token, "source": "nordnet"},
        files={"file": ("export.csv", raw, "text/csv")},
    )
    assert "Replace the current transactions" in again.text
    pending = again.text.split('name="pending" value="', 1)[1].split('"', 1)[0]
    refused = client.post(
        "/import/confirm",
        data={"csrf": token, "pending": pending, "replace": "false"},
    )
    assert refused.status_code == 400
    assert paths.transactions_path.read_text(encoding="utf-8") == before
    saved = client.post(
        "/import/confirm",
        data={"csrf": token, "pending": pending, "replace": "true"},
        follow_redirects=True,
    )
    assert saved.status_code == 200
    assert "Imported " in saved.text


def test_the_monthly_reminder_follows_the_setting(tmp_path: Path) -> None:
    assert reminder_due(None, date(2026, 12, 20), enabled=False) is False
    assert reminder_due(None, date(2026, 12, 20), enabled=True) is True
    assert reminder_due(date(2026, 12, 1), date(2026, 12, 20), enabled=True) is False
    assert reminder_due(date(2026, 11, 30), date(2026, 12, 20), enabled=True) is True
    paths = _paths(tmp_path)
    paths.settings_path.write_text("import_reminder: true\n", encoding="utf-8")
    client = TestClient(create_app(paths))
    page = client.get("/")
    assert "This month's Nordnet export has not been imported." in page.text
    token = _token(client)
    preview = client.post(
        "/import/preview",
        data={"csrf": token, "source": "nordnet"},
        files={"file": ("export.csv", EXPORT.read_bytes(), "text/csv")},
    )
    pending = preview.text.split('name="pending" value="', 1)[1].split('"', 1)[0]
    client.post(
        "/import/confirm",
        data={"csrf": token, "pending": pending, "replace": "true"},
    )
    assert "This month's Nordnet export has not been imported." not in client.get("/").text
    assert "last_nordnet_import:" in paths.settings_path.read_text(encoding="utf-8")
