"""Filesystem locations for the local UI.

Private portfolio files live under ``data/private/`` and are gitignored.
The command copies the fictional examples there on first start.
"""

import os
import shutil
import stat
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
    watchlist_path: Path
    settings_path: Path
    example_watchlist: Path


def demo_root() -> Path:
    """Fictional examples, from a checkout or from the installed package."""

    packaged = Path(__file__).resolve().parent.parent / "demo"
    if (packaged / "portfolio.yaml").exists():
        return packaged
    checkout = Path(__file__).resolve().parents[3] / "examples"
    if (checkout / "portfolio.yaml").exists():
        return checkout
    cwd_examples = Path.cwd() / "examples"
    if (cwd_examples / "portfolio.yaml").exists():
        return cwd_examples
    raise FileNotFoundError(
        "The demo portfolio is not available. Install the package from the repository, "
        "or run the command from a checkout that contains examples/."
    )


def default_paths(root: Path | None = None) -> WebPaths:
    """Paths for a checkout, or for a tool install when the checkout is absent."""

    if root is not None:
        examples = root / "examples"
        private = root / "data" / "private"
    else:
        cwd = Path.cwd()
        if (cwd / "examples" / "portfolio.yaml").exists():
            examples = cwd / "examples"
            private = cwd / "data" / "private"
        else:
            examples = demo_root()
            private = Path.home() / ".local" / "share" / "investment-signals"
    return WebPaths(
        portfolio_path=private / "portfolio.yaml",
        transactions_path=private / "transactions.csv",
        db_path=private / "signals.db",
        market_dir=examples / "market",
        news_dir=examples / "news",
        reports_dir=examples / "reports",
        example_portfolio=examples / "portfolio.yaml",
        example_transactions=examples / "transactions.csv",
        watchlist_path=private / "watchlist.yaml",
        settings_path=private / "settings.yaml",
        example_watchlist=examples / "watchlist.yaml",
    )


def document_dirs(paths: WebPaths) -> tuple[Path | None, Path | None]:
    """News and report folders for a brief of the private portfolio.

    The owner's own ``news/`` and ``reports/`` next to the portfolio come
    first. The fictional example notes are only for the example portfolio:
    notes about Atlas Devices or Fjord Trucks say nothing about someone else's holdings.
    """

    private = paths.portfolio_path.parent
    own_news, own_reports = private / "news", private / "reports"
    if own_news.is_dir() or own_reports.is_dir():
        return (
            own_news if own_news.is_dir() else None,
            own_reports if own_reports.is_dir() else None,
        )
    if _is_example(paths):
        return (
            paths.news_dir if paths.news_dir.is_dir() else None,
            paths.reports_dir if paths.reports_dir.is_dir() else None,
        )
    return None, None


def _is_example(paths: WebPaths) -> bool:
    from investment_signals.plugins.investing.portfolio import PortfolioError, load_portfolio

    try:
        mine = load_portfolio(paths.portfolio_path).name
        example = load_portfolio(paths.example_portfolio).name
    except (PortfolioError, OSError):
        return False
    return mine == example


def price_store_path(paths: WebPaths) -> Path:
    """SQLite file of saved closes and fundamentals, next to the portfolio."""

    return paths.db_path.parent / "prices.sqlite"


def suggestions_path(paths: WebPaths) -> Path:
    """Saved daily suggestions, next to the other private files."""

    return paths.settings_path.parent / "suggestions.json"


def targets_path(paths: WebPaths) -> Path:
    """Saved target weights, next to the other private files."""

    return paths.settings_path.parent / "targets.yaml"


def feeds_path(paths: WebPaths) -> Path:
    """Saved feed addresses of the companies, next to the other private files."""

    return paths.settings_path.parent / "feeds.yaml"


def alerts_path(paths: WebPaths) -> Path:
    """Saved alert limits of the holdings, next to the other private files."""

    return paths.settings_path.parent / "alerts.yaml"


def alerts_memory_path(paths: WebPaths) -> Path:
    """What the alert messages have already told, next to the other private files."""

    return paths.settings_path.parent / "alerts-told.json"


def checked_path(paths: WebPaths) -> Path:
    """Data findings the owner marked as correct, next to the other private files."""

    return paths.settings_path.parent / "data-checked.json"


def password_path(paths: WebPaths) -> Path:
    """The scrypt hash of the dashboard password, next to the other private files."""

    return paths.settings_path.parent / "password-hash"


def api_keys_path(paths: WebPaths) -> Path:
    """The hashes of the import API keys, next to the other private files."""

    return paths.settings_path.parent / "api-keys.json"


def api_log_path(paths: WebPaths) -> Path:
    """What the import API has saved, next to the other private files."""

    return paths.settings_path.parent / "api-log.jsonl"


def health_path(paths: WebPaths) -> Path:
    """What the health messages have already told, next to the other private files."""

    return paths.settings_path.parent / "health-told.json"


def lock_private_folder(folder: Path) -> bool:
    """Let only the owner open the folder and the files in it. False when that did not work.

    The rights of the owner stay as they are, and links are not followed. The
    folder is closed first, so nobody gets in while the files are gone through.
    """

    folder = folder.resolve()
    try:
        _only_owner(folder)
    except OSError:
        return False
    for place, folders, names in os.walk(folder):
        for name in (*folders, *names):
            try:
                _only_owner(Path(place, name))
            except OSError:
                # SQLite removes its journal, and the folder is closed in any case.
                continue
    return not folder.stat().st_mode & 0o077


def _only_owner(path: Path) -> None:
    mode = path.lstat().st_mode
    if not stat.S_ISLNK(mode) and mode & 0o077:
        path.chmod(stat.S_IMODE(mode) & 0o700)


def ensure_demo_files(paths: WebPaths) -> None:
    """Copy the fictional examples into the private folder when it is empty."""

    paths.portfolio_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not paths.portfolio_path.exists():
        shutil.copyfile(paths.example_portfolio, paths.portfolio_path)
    if not paths.transactions_path.exists():
        shutil.copyfile(paths.example_transactions, paths.transactions_path)
    if not paths.watchlist_path.exists() and paths.example_watchlist.exists():
        shutil.copyfile(paths.example_watchlist, paths.watchlist_path)
    lock_private_folder(paths.portfolio_path.parent)
