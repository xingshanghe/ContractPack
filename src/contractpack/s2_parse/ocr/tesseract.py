"""Tesseract OCR provider (optional extra: contractpack[ocr])."""

from __future__ import annotations

import io
import shutil

from contractpack.hashing import page_id
from contractpack.models.types import PARSER_VER, Block, Page

_OCR_VER = "tesseract@5"


class TesseractOcrProvider:
    def version(self) -> str:
        return _OCR_VER

    def available(self) -> bool:
        if shutil.which("tesseract") is None:
            return False
        try:
            import pytesseract  # noqa: F401
            from PIL import Image  # noqa: F401
        except ImportError:
            return False
        return True

    def ocr_image(
        self,
        blob: bytes,
        *,
        lang: str = "chi_sim+eng",
    ) -> tuple[list[Page], list[Block]]:
        import pytesseract
        from PIL import Image

        img = Image.open(io.BytesIO(blob))
        width, height = img.size
        text = pytesseract.image_to_string(img, lang=lang) or ""
        return self._blocks_from_text(
            blob,
            page_no=1,
            text=text,
            width=float(width),
            height=float(height),
        )

    def ocr_pdf_pages(
        self,
        blob: bytes,
        page_nos: list[int],
        *,
        lang: str = "chi_sim+eng",
        dpi: int = 200,
    ) -> tuple[list[Page], list[Block]]:
        import pytesseract
        import pypdfium2 as pdfium
        from PIL import Image

        pdf = pdfium.PdfDocument(blob)
        pages: list[Page] = []
        blocks: list[Block] = []
        order = 0
        global_char = 0
        try:
            for no in page_nos:
                idx = no - 1
                if idx < 0 or idx >= len(pdf):
                    pages.append(
                        Page(
                            no=no,
                            width=595.0,
                            height=842.0,
                            status="failed",
                            adapter="tesseract",
                            coverage=0.0,
                            page_id=page_id(blob, no, PARSER_VER, self.version()),
                            reason_code="page_failed",
                        )
                    )
                    continue

                page = pdf[idx]
                bitmap = page.render(scale=dpi / 72.0)
                pil = bitmap.to_pil()
                if not isinstance(pil, Image.Image):
                    pil = Image.fromarray(pil)
                try:
                    text = pytesseract.image_to_string(pil, lang=lang) or ""
                    width, height = pil.size
                    page_obj, page_blocks, order, global_char = self._page_and_blocks(
                        blob,
                        page_no=no,
                        text=text,
                        width=float(width),
                        height=float(height),
                        order=order,
                        global_char=global_char,
                    )
                    pages.append(page_obj)
                    blocks.extend(page_blocks)
                finally:
                    pil.close()
        finally:
            pdf.close()

        return pages, blocks

    def _blocks_from_text(
        self,
        blob: bytes,
        *,
        page_no: int,
        text: str,
        width: float,
        height: float,
    ) -> tuple[list[Page], list[Block]]:
        page, blocks, _, _ = self._page_and_blocks(
            blob,
            page_no=page_no,
            text=text,
            width=width,
            height=height,
            order=0,
            global_char=0,
        )
        return [page], blocks

    def _page_and_blocks(
        self,
        blob: bytes,
        *,
        page_no: int,
        text: str,
        width: float,
        height: float,
        order: int,
        global_char: int,
    ) -> tuple[Page, list[Block], int, int]:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        blocks: list[Block] = []
        for ln in lines:
            start = global_char
            end = start + len(ln)
            blocks.append(
                Block(
                    id=f"b_{order + 1}",
                    page=page_no,
                    type="paragraph",
                    text=ln,
                    order=order,
                    bbox=None,
                    style={"source": "ocr"},
                    char_span=[start, end],
                )
            )
            global_char = end + 1
            order += 1

        status = "ok" if blocks else "failed"
        reason = "page_ok" if blocks else "empty_text"
        page = Page(
            no=page_no,
            width=width,
            height=height,
            status=status,  # type: ignore[arg-type]
            adapter="tesseract",
            coverage=1.0 if blocks else 0.0,
            page_id=page_id(blob, page_no, PARSER_VER, self.version()),
            reason_code=reason,
            ocr_conf=None,
        )
        return page, blocks, order, global_char
