"""Publish a GitHub release for each version in CHANGELOG.md that has none.

``.github/workflows/release.yml`` runs this after a merge to main. The version of
that commit gets its tag here. An older version is published only when its tag
is there already, because this script cannot know which commit it was.
"""

import json
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Sequence
from pathlib import Path

REPOSITORY = "https://github.com/Hapenkoodi/investment-signals"
FIRST = (1, 1, 0)
_SECTION = re.compile(r"^## \[(\d+\.\d+\.\d+)\][^\n]*\n(.*?)(?=^## \[|\Z)", re.S | re.M)

Run = Callable[[Sequence[str]], str]


def notes(changelog: str) -> dict[str, str]:
    """The text of each version. Links to files lead to the files of that version."""

    return {
        version: re.sub(r"\]\((?!https?://|#)", f"]({REPOSITORY}/blob/v{version}/", text.strip())
        for version, text in _SECTION.findall(changelog)
    }


def number(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def missing(versions: Sequence[str], current: str, tags: set[str], released: set[str]) -> list[str]:
    """The versions to publish, the oldest first."""

    return [
        version
        for version in sorted(versions, key=number)
        if number(version) >= FIRST
        and f"v{version}" not in released
        and (version == current or f"v{version}" in tags)
    ]


def _run(command: Sequence[str]) -> str:
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def publish(root: Path, commit: str, run: Run = _run) -> list[str]:
    """Publish what is missing, and return the versions."""

    texts = notes((root / "CHANGELOG.md").read_text(encoding="utf-8"))
    current = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    if current not in texts:
        raise SystemExit(f"CHANGELOG.md has no section for {current}.")
    listed = run(["gh", "release", "list", "--limit", "500", "--json", "tagName"])
    released = {item["tagName"] for item in json.loads(listed)}
    refs = run(["git", "ls-remote", "--tags", "--refs", "origin"])
    tags = {line.rsplit("/", 1)[-1] for line in refs.splitlines()}
    chosen = missing(list(texts), current, tags, released)
    for version in chosen:
        tag = f"v{version}"
        latest = "true" if version == current else "false"
        command = ["gh", "release", "create", tag, "--title", tag, "--notes", texts[version]]
        run([*command, f"--latest={latest}", "--target", commit])
    return chosen


if __name__ == "__main__":
    for item in publish(Path(__file__).resolve().parents[1], sys.argv[1]):
        print(f"published v{item}")
