"""PaddleOCR provider registry wiring (no live paddle required)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from contractpack.errors import ReasonCode, RejectError
from contractpack.s2_parse.ocr.registry import resolve_ocr_provider
from contractpack.s2_parse.ocr.stub import StubOcrProvider


def test_resolve_paddle_fail_closed_when_unavailable() -> None:
    with patch("contractpack.s2_parse.ocr.registry._try_paddle", return_value=None):
        with pytest.raises(RejectError) as ei:
            resolve_ocr_provider("paddle")
    assert ei.value.reason == ReasonCode.UNSUPPORTED_FORMAT


def test_resolve_auto_prefers_paddle_when_available() -> None:
    fake = MagicMock()
    fake.available.return_value = True
    fake.version.return_value = "paddleocr@3"
    with patch("contractpack.s2_parse.ocr.registry._try_paddle", return_value=fake):
        provider = resolve_ocr_provider("auto")
    assert provider is fake


def test_resolve_auto_falls_back_to_stub_without_engines() -> None:
    with (
        patch("contractpack.s2_parse.ocr.registry._try_paddle", return_value=None),
        patch("contractpack.s2_parse.ocr.registry._try_tesseract", return_value=None),
    ):
        provider = resolve_ocr_provider("auto")
    assert isinstance(provider, StubOcrProvider)


def test_paddle_provider_available_false_on_import_error() -> None:
    from contractpack.s2_parse.ocr.paddle import PaddleOcrProvider

    provider = PaddleOcrProvider()
    real_import = __import__

    def _import(name: str, *args: object, **kwargs: object):  # type: ignore[no-untyped-def]
        if name == "paddleocr" or name.startswith("paddleocr."):
            raise ImportError("no paddleocr")
        return real_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=_import):
        assert provider.available() is False


def test_paddle_ocr_image_parses_mock_predict(tmp_path: Path) -> None:
    from contractpack.s2_parse.ocr.paddle import PaddleOcrProvider

    png = tmp_path / "x.png"
    png.write_bytes(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753"
            "de0000000c4944415408d763f8ffff3f0005fe02fea57b032a0000000049454e44ae426082"
        )
    )

    mock_engine = MagicMock()
    mock_engine.predict.return_value = [
        {"rec_texts": ["第一条 总则", "本合同由双方签订"], "rec_scores": [0.99, 0.98]}
    ]

    provider = PaddleOcrProvider()
    with (
        patch.object(PaddleOcrProvider, "available", return_value=True),
        patch.object(provider, "_engine", return_value=mock_engine),
    ):
        pages, blocks = provider.ocr_image(png.read_bytes())
    assert pages[0].status == "ok"
    assert any("总则" in b.text for b in blocks)
    assert pages[0].adapter == "paddleocr"
