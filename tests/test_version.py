"""The version shown in the dashboard is the one in every release file.

AGENTS.md asks every behavior change to raise the version. This test fails when
the package, the lock file, and the changelog disagree.
"""

import re
import tomllib
from pathlib import Path

from investment_signals import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_package_lock_and_changelog_agree_on_the_version() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["version"] == __version__
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked = next(item for item in lock["package"] if item["name"] == "investment-signals")
    assert locked["version"] == __version__
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    newest = re.search(r"^## \[(\d+\.\d+\.\d+)\]", changelog, flags=re.MULTILINE)
    assert newest is not None, "CHANGELOG.md has no version section"
    assert newest.group(1) == __version__, (
        f"CHANGELOG.md starts with {newest.group(1)}, the package is {__version__}. "
        "Add a section for the new version. See AGENTS.md."
    )
