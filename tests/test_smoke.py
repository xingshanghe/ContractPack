import pytest

import contractpack
from contractpack.cli import main


def test_version() -> None:
    assert contractpack.__version__ == "0.0.1"


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "contractpack 0.0.1" in capsys.readouterr().out


def test_cli_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    out = capsys.readouterr().out.lower()
    assert "usage:" in out
    assert "parse" in out


def test_cli_reserved_command(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["parse", "a.docx"])
    assert exc.value.code == 2
    assert "0.1.0" in capsys.readouterr().err
