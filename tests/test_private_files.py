"""Private portfolio files stay out of git. Only the placeholder is tracked."""

import os
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from investment_signals.cli import app
from investment_signals.web.paths import default_paths, ensure_demo_files, lock_private_folder

ROOT = Path(__file__).resolve().parents[1]


def test_private_data_is_not_tracked() -> None:
    tracked = subprocess.check_output(
        ["git", "ls-files", "data/private"],
        cwd=ROOT,
        text=True,
    ).splitlines()
    assert tracked == ["data/private/.gitkeep"]


def _mode(path: Path) -> int:
    return path.lstat().st_mode & 0o777


def _open_folder(root: Path) -> Path:
    """A private folder as earlier versions left it, readable by everybody."""

    folder = root / "data" / "private"
    (folder / "news").mkdir(parents=True)
    for name in ("portfolio.yaml", "signals.db", "news/note.md"):
        (folder / name).write_text("x")
        (folder / name).chmod(0o664)
    (folder / "news").chmod(0o775)
    folder.chmod(0o775)
    return folder


def test_only_the_owner_can_open_the_private_files(tmp_path: Path) -> None:
    folder = _open_folder(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("x")
    outside.chmod(0o644)
    (folder / "link").symlink_to(outside)
    (folder / "read-only").write_text("x")
    (folder / "read-only").chmod(0o444)

    assert lock_private_folder(folder)
    assert (_mode(folder), _mode(folder / "news")) == (0o700, 0o700)
    for name in ("portfolio.yaml", "signals.db", "news/note.md"):
        assert _mode(folder / name) == 0o600
    assert _mode(folder / "read-only") == 0o400
    assert _mode(outside) == 0o644


def test_a_private_folder_behind_a_link_is_closed_too(tmp_path: Path) -> None:
    folder = _open_folder(tmp_path)
    (tmp_path / "way").symlink_to(folder)
    assert lock_private_folder(tmp_path / "way")
    assert _mode(folder) == 0o700


def test_new_example_files_are_private(tmp_path: Path) -> None:
    (tmp_path / "examples").symlink_to(ROOT / "examples")
    before = os.umask(0o002)
    try:
        ensure_demo_files(default_paths(tmp_path))
    finally:
        os.umask(before)
    folder = tmp_path / "data" / "private"
    assert _mode(folder) == 0o700
    assert {_mode(item) for item in folder.iterdir()} == {0o600}


def test_any_command_closes_the_folder_and_tells_when_it_cannot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "examples").symlink_to(ROOT / "examples")
    monkeypatch.chdir(tmp_path)
    assert CliRunner().invoke(app, ["plugins"]).exit_code == 0
    assert not (tmp_path / "data").exists()

    folder = _open_folder(tmp_path)
    assert CliRunner().invoke(app, ["plugins"]).exit_code == 0
    assert _mode(folder) == 0o700

    def refuse(self: Path, mode: int) -> None:
        raise PermissionError

    folder.chmod(0o755)
    monkeypatch.setattr(Path, "chmod", refuse)
    told = CliRunner().invoke(app, ["plugins"])
    assert told.exit_code == 0
    assert "Other users" in told.stderr
