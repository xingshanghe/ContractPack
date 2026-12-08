"""OCR provider protocol."""

from __future__ import annotations

from typing import Protocol

from contractpack.models.types import Block, Page


class OcrProvider(Protocol):
    def version(self) -> str: ...

    def available(self) -> bool: ...

    def ocr_image(
        self,
        blob: bytes,
        *,
        lang: str = "chi_sim+eng",
    ) -> tuple[list[Page], list[Block]]: ...

    def ocr_pdf_pages(
        self,
        blob: bytes,
        page_nos: list[int],
        *,
        lang: str = "chi_sim+eng",
        dpi: int = 200,
    ) -> tuple[list[Page], list[Block]]: ...
