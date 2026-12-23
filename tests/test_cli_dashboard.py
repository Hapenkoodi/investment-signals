"""The bare command starts the local dashboard and can import a broker file."""

from pathlib import Path

import pytest
import uvicorn
from typer.testing import CliRunner

from investment_signals.cli import app, listen_sockets, network_warning
from investment_signals.web.paths import demo_root

ROOT = Path(__file__).resolve().parents[1]
RUNNER = CliRunner()


def test_no_arguments_starts_the_dashboard_without_opening_a_browser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called: dict[str, object] = {}

    def fake_serve(*, host: str, port: int, open_browser: bool) -> None:
        called["host"] = host
        called["port"] = port
        called["open"] = open_browser

    monkeypatch.setattr("investment_signals.cli.serve_local", fake_serve)
    result = RUNNER.invoke(app, ["--no-browser", "--port", "8123"])
    assert result.exit_code == 0, result.stderr
    assert called == {"host": "127.0.0.1", "port": 8123, "open": False}

    result = RUNNER.invoke(app, ["web", "--no-browser", "--host", "0.0.0.0"])
    assert result.exit_code == 0, result.stderr
    assert called == {"host": "0.0.0.0", "port": 8000, "open": False}


def test_listening_beyond_localhost_warns_about_plain_http() -> None:
    assert network_warning("127.0.0.1") is None
    assert network_warning("localhost") is None
    warning = network_warning("192.168.1.20")
    assert warning is not None
    assert "plain http" in warning
    assert "VPN" in warning


def test_import_csv_command_uses_the_sample(tmp_path: Path) -> None:
    result = RUNNER.invoke(
        app,
        [
            "import-csv",
            "--source",
            "op",
            "--file",
            str(ROOT / "examples" / "imports" / "op.csv"),
            "--portfolio",
            str(tmp_path / "portfolio.yaml"),
            "--transactions",
            str(tmp_path / "transactions.csv"),
        ],
    )
    assert result.exit_code == 0, result.stderr
    assert "imported=2" in result.stdout
    assert "AURA.EX" in result.stdout


def test_demo_root_finds_the_checkout_examples() -> None:
    root = demo_root()
    assert (root / "portfolio.yaml").exists()
    assert (root / "market").is_dir()


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("127.0.0.1", ["127.0.0.1"]),
        ("localhost", ["127.0.0.1"]),
        ("0.0.0.0", ["0.0.0.0"]),
        # A second loopback address stands in for a home network address.
        ("127.0.0.2", ["127.0.0.2", "127.0.0.1"]),
    ],
)
def test_this_machine_is_reached_at_localhost_with_any_host(host: str, expected: list[str]) -> None:
    sockets = listen_sockets(uvicorn.Config("unused:app", host=host, port=0))
    try:
        assert [sock.getsockname()[0] for sock in sockets] == expected
        assert len({sock.getsockname()[1] for sock in sockets}) == 1
    finally:
        for sock in sockets:
            sock.close()
