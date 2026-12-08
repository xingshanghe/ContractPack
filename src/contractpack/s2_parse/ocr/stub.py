"""OCR stub provider: explicit failed pages without running an engine."""

from __future__ import annotations

import io

from contractpack.hashing import page_id
from contractpack.models.types import PARSER_VER, Block, Page


class StubOcrProvider:
    def version(self) -> str:
        return "ocr_stub"

    def available(self) -> bool:
        return False

    def ocr_image(
        self,
        blob: bytes,
        *,
        lang: str = "chi_sim+eng",
    ) -> tuple[list[Page], list[Block]]:
        return self._stub_pages(blob, [1])

    def ocr_pdf_pages(
        self,
        blob: bytes,
        page_nos: list[int],
        *,
        lang: str = "chi_sim+eng",
        dpi: int = 200,
    ) -> tuple[list[Page], list[Block]]:
        return self._stub_pages(blob, page_nos)

    def _stub_pages(
        self,
        blob: bytes,
        page_nos: list[int],
        *,
        widths: dict[int, float] | None = None,
        heights: dict[int, float] | None = None,
    ) -> tuple[list[Page], list[Block]]:
        widths = widths or {}
        heights = heights or {}
        pages: list[Page] = []
        for no in page_nos:
            pages.append(
                Page(
                    no=no,
                    width=float(widths.get(no, 595.0)),
                    height=float(heights.get(no, 842.0)),
                    status="failed",
                    adapter="ocr_planned",
                    coverage=0.0,
                    page_id=page_id(blob, no, PARSER_VER, self.version()),
                    reason_code="ocr_not_executed",
                )
            )
        return pages, []


def pdf_page_count(blob: bytes) -> int:
    from pypdf import PdfReader

    return max(1, len(PdfReader(io.BytesIO(blob)).pages))
