import pytest

import contractpack
from contractpack.cli import main


def test_version() -> None:
    assert contractpack.__version__ == "0.1.0"


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "contractpack 0.1.0" in capsys.readouterr().out


def test_cli_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    out = capsys.readouterr().out.lower()
    assert "usage:" in out
    assert "run" in out
    assert "route" in out
    assert "verify" in out
