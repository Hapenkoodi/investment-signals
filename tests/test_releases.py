"""Each version in the changelog gets one release on GitHub."""

import importlib.util
import json
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("releases", ROOT / "scripts/publish_releases.py")
assert _SPEC is not None and _SPEC.loader is not None
releases = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(releases)

LOG = """# Changelog

## [1.10.0] - 2026-01-03

- New ([docs](docs/new.md), [site](https://example.com)).

## [1.9.0] - 2026-01-02

- Middle.

## [1.2.0] - 2026-01-01

- Old.

## [1.0.0] - 2025-01-01

- First.
"""


def test_links_lead_to_the_files_of_the_version() -> None:
    text = releases.notes(LOG)["1.10.0"]
    assert "/blob/v1.10.0/docs/new.md)" in text
    assert "(https://example.com)" in text
    assert releases.notes(LOG)["1.0.0"] == "- First."


def test_only_what_is_missing_is_published_and_the_oldest_first(tmp_path: Path) -> None:
    (tmp_path / "CHANGELOG.md").write_text(LOG, encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.10.0"\n', encoding="utf-8")
    calls: list[Sequence[str]] = []

    def run(command: Sequence[str]) -> str:
        if command[:3] == ["gh", "release", "list"]:
            return json.dumps([{"tagName": "v1.0.0"}])
        if command[0] == "git":
            return "abc\trefs/tags/v1.0.0\nabc\trefs/tags/v1.2.0\n"
        calls.append(command)
        return ""

    # 1.9.0 has no tag, so its commit is not known.
    assert releases.publish(tmp_path, "abc123", run) == ["1.2.0", "1.10.0"]
    assert "--latest=false" in calls[0]
    assert "--latest=true" in calls[1]
    assert calls[1][-2:] == ["--target", "abc123"]


def test_the_real_changelog_has_the_current_version() -> None:
    from investment_signals import __version__

    assert releases.notes((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))[__version__]
