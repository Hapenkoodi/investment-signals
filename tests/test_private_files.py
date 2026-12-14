"""Private portfolio files stay out of git. Only the placeholder is tracked."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_private_data_is_not_tracked() -> None:
    tracked = subprocess.check_output(
        ["git", "ls-files", "data/private"],
        cwd=ROOT,
        text=True,
    ).splitlines()
    assert tracked == ["data/private/.gitkeep"]
