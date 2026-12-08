"""Resolve OCR provider from config."""

from __future__ import annotations

from contractpack.errors import ReasonCode, RejectError
from contractpack.s2_parse.ocr.base import OcrProvider
from contractpack.s2_parse.ocr.stub import StubOcrProvider


def _try_paddle() -> OcrProvider | None:
    try:
        from contractpack.s2_parse.ocr.paddle import PaddleOcrProvider

        provider = PaddleOcrProvider()
        if provider.available():
            return provider
    except Exception:  # noqa: BLE001
        return None
    return None


def _try_tesseract() -> OcrProvider | None:
    try:
        from contractpack.s2_parse.ocr.tesseract import TesseractOcrProvider

        provider = TesseractOcrProvider()
        if provider.available():
            return provider
    except Exception:  # noqa: BLE001
        return None
    return None


def resolve_ocr_provider(engine: str = "auto") -> OcrProvider:
    """
    engine:
      - none/stub/off: always stub
      - paddle/paddleocr: require PaddleOCR (fail closed)
      - tesseract: require Tesseract (fail closed)
      - auto: paddle → tesseract → stub
    """
    name = (engine or "auto").strip().lower()
    if name in {"none", "stub", "off", "false"}:
        return StubOcrProvider()

    if name in {"paddle", "paddleocr", "paddleocr_vl"}:
        provider = _try_paddle()
        if provider is not None:
            return provider
        raise RejectError(
            ReasonCode.UNSUPPORTED_FORMAT,
            "ocr_engine=paddle requested but paddleocr/deps unavailable",
        )

    if name == "tesseract":
        provider = _try_tesseract()
        if provider is not None:
            return provider
        raise RejectError(
            ReasonCode.UNSUPPORTED_FORMAT,
            "ocr_engine=tesseract requested but Tesseract/deps unavailable",
        )

    if name == "auto":
        return _try_paddle() or _try_tesseract() or StubOcrProvider()

    # Unknown engine name → safe stub (do not reject parse).
    return StubOcrProvider()
