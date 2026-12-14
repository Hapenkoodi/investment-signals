"""Filesystem locations for the local UI.

Private portfolio files live under ``data/private/`` and are gitignored.
The command copies the fictional examples there on first start.
"""

import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class WebPaths:
    """Paths the app reads and writes. Tests pass a temporary directory."""

    portfolio_path: Path
    transactions_path: Path
    db_path: Path
    market_dir: Path
    news_dir: Path
    reports_dir: Path
    example_portfolio: Path
    example_transactions: Path


def default_paths(root: Path | None = None) -> WebPaths:
    """Paths for a checkout, resolved from the working directory."""

    base = root or Path.cwd()
    private = base / "data" / "private"
    return WebPaths(
        portfolio_path=private / "portfolio.yaml",
        transactions_path=private / "transactions.csv",
        db_path=private / "signals.db",
        market_dir=base / "examples" / "market",
        news_dir=base / "examples" / "news",
        reports_dir=base / "examples" / "reports",
        example_portfolio=base / "examples" / "portfolio.yaml",
        example_transactions=base / "examples" / "transactions.csv",
    )


def ensure_demo_files(paths: WebPaths) -> None:
    """Copy the fictional examples into the private folder when it is empty."""

    paths.portfolio_path.parent.mkdir(parents=True, exist_ok=True)
    if not paths.portfolio_path.exists():
        shutil.copyfile(paths.example_portfolio, paths.portfolio_path)
    if not paths.transactions_path.exists():
        shutil.copyfile(paths.example_transactions, paths.transactions_path)
