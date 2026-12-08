"""PaddleOCR provider (optional extra: contractpack[ocr-paddle])."""

from __future__ import annotations

import io
import tempfile
from pathlib import Path
from typing import Any

from contractpack.hashing import page_id
from contractpack.models.types import PARSER_VER, Block, Page

_OCR_VER = "paddleocr@3"


class PaddleOcrProvider:
    def __init__(self) -> None:
        self._cached: Any | None = None

    def version(self) -> str:
        return _OCR_VER

    def available(self) -> bool:
        try:
            import paddleocr  # noqa: F401
        except Exception:
            return False
        return True

    def _engine(self) -> Any:
        if self._cached is not None:
            return self._cached
        from paddleocr import PaddleOCR

        try:
            self._cached = PaddleOCR(
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
            )
        except TypeError:
            # PaddleOCR 2.x kwargs
            self._cached = PaddleOCR(use_angle_cls=True, lang="ch", show_log=False)
        return self._cached

    def ocr_image(
        self,
        blob: bytes,
        *,
        lang: str = "chi_sim+eng",
    ) -> tuple[list[Page], list[Block]]:
        _ = lang  # Paddle model pack encodes language; keep signature compatible.
        lines, scores = self._predict_image_bytes(blob)
        width, height = _image_size(blob)
        page, blocks, _, _ = self._page_from_lines(
            blob,
            page_no=1,
            lines=lines,
            scores=scores,
            width=width,
            height=height,
            order_start=0,
            global_char=0,
        )
        return [page], blocks

    def ocr_pdf_pages(
        self,
        blob: bytes,
        page_nos: list[int],
        *,
        lang: str = "chi_sim+eng",
        dpi: int = 200,
    ) -> tuple[list[Page], list[Block]]:
        _ = lang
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
                            adapter="paddleocr",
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
                    buf = io.BytesIO()
                    pil.save(buf, format="PNG")
                    lines, scores = self._predict_image_bytes(buf.getvalue())
                    page_obj, page_blocks, order, global_char = self._page_from_lines(
                        blob,
                        page_no=no,
                        lines=lines,
                        scores=scores,
                        width=float(pil.size[0]),
                        height=float(pil.size[1]),
                        order_start=order,
                        global_char=global_char,
                    )
                    pages.append(page_obj)
                    blocks.extend(page_blocks)
                finally:
                    pil.close()
        finally:
            pdf.close()
        return pages, blocks

    def _predict_image_bytes(self, blob: bytes) -> tuple[list[str], list[float]]:
        engine = self._engine()
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp.write(blob)
            tmp_path = tmp.name
        try:
            result = None
            if hasattr(engine, "predict"):
                result = engine.predict(tmp_path)
            elif hasattr(engine, "ocr"):
                result = engine.ocr(tmp_path)
            return _normalize_ocr_result(result)
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def _page_from_lines(
        self,
        blob: bytes,
        *,
        page_no: int,
        lines: list[str],
        scores: list[float],
        width: float,
        height: float,
        order_start: int,
        global_char: int,
    ) -> tuple[Page, list[Block], int, int]:
        blocks: list[Block] = []
        order = order_start
        for i, text in enumerate(lines):
            text = (text or "").strip()
            if not text:
                continue
            start = global_char
            end = start + len(text)
            conf = scores[i] if i < len(scores) else None
            style: dict[str, object] = {"source": "ocr"}
            if conf is not None:
                style["ocr_conf"] = float(conf)
            blocks.append(
                Block(
                    id=f"b_{order + 1}",
                    page=page_no,
                    type="paragraph",
                    text=text,
                    order=order,
                    bbox=None,
                    style=style,
                    char_span=[start, end],
                )
            )
            global_char = end + 1
            order += 1

        mean_conf = None
        if scores:
            mean_conf = sum(float(s) for s in scores) / len(scores)
        status = "ok" if blocks else "failed"
        reason = "page_ok" if blocks else "empty_text"
        page = Page(
            no=page_no,
            width=width,
            height=height,
            status=status,  # type: ignore[arg-type]
            adapter="paddleocr",
            coverage=1.0 if blocks else 0.0,
            page_id=page_id(blob, page_no, PARSER_VER, self.version()),
            reason_code=reason,
            ocr_conf=mean_conf,
        )
        return page, blocks, order, global_char


def _image_size(blob: bytes) -> tuple[float, float]:
    try:
        from PIL import Image

        with Image.open(io.BytesIO(blob)) as img:
            w, h = img.size
            return float(w), float(h)
    except Exception:  # noqa: BLE001
        return 595.0, 842.0


def _normalize_ocr_result(result: Any) -> tuple[list[str], list[float]]:
    """Normalize PaddleOCR 2.x / 3.x result shapes to (texts, scores)."""
    if result is None:
        return [], []

    # 3.x: list of OCRResult dict-like with rec_texts / rec_scores
    if isinstance(result, list) and result and isinstance(result[0], dict):
        texts: list[str] = []
        scores: list[float] = []
        for res in result:
            rts = res.get("rec_texts") or []
            rsc = res.get("rec_scores") or []
            texts.extend([str(t) for t in rts])
            scores.extend([float(s) for s in rsc])
        return texts, scores

    # 3.x object with attributes
    if isinstance(result, list) and result and hasattr(result[0], "get"):
        texts = []
        scores = []
        for res in result:
            rts = res.get("rec_texts") or []
            rsc = res.get("rec_scores") or []
            texts.extend([str(t) for t in rts])
            scores.extend([float(s) for s in rsc])
        return texts, scores

    # 2.x: [[ [box, (text, score)], ... ]] or None
    if isinstance(result, list):
        texts = []
        scores = []
        pages = result
        # Sometimes a single page list
        if pages and pages[0] is not None and isinstance(pages[0], list):
            if pages[0] and isinstance(pages[0][0], (list, tuple)) and len(pages[0][0]) == 2:
                for page in pages:
                    if not page:
                        continue
                    for item in page:
                        try:
                            _box, pair = item
                            text, score = pair
                            texts.append(str(text))
                            scores.append(float(score))
                        except Exception:  # noqa: BLE001
                            continue
                return texts, scores
        # Flat page lines
        for item in pages:
            if item is None:
                continue
            if isinstance(item, (list, tuple)) and len(item) == 2 and not isinstance(item[0], (int, float)):
                try:
                    _box, pair = item
                    text, score = pair
                    texts.append(str(text))
                    scores.append(float(score))
                except Exception:  # noqa: BLE001
                    continue
        return texts, scores

    return [], []
