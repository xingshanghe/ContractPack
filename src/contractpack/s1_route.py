"""S1: deterministic format/quality routing (no models)."""

from __future__ import annotations

import io
import zipfile
from typing import Any

from contractpack.errors import ReasonCode, RejectError
from contractpack.hashing import sha256_hex
from contractpack.models.types import Probe, RoutePlan, Tier
from contractpack.s0_ingest import IngestResult

try:
    from contractpack.config import RouteSettings
except ImportError:  # pragma: no cover
    RouteSettings = None  # type: ignore[misc, assignment]

_PLAIN_SUFFIXES = {"txt", "md", "markdown", "text"}
_HTML_SUFFIXES = {"html", "htm"}
_IMAGE_SUFFIXES = {"jpg", "jpeg", "png", "tif", "tiff"}


def _is_docx(blob: bytes) -> bool:
    if not blob.startswith(b"PK"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            names = set(zf.namelist())
        return "word/document.xml" in names
    except zipfile.BadZipFile:
        return False


def _is_ofd(blob: bytes) -> bool:
    if not blob.startswith(b"PK"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            names = set(zf.namelist())
        return "OFD.xml" in names or any(n.endswith("/OFD.xml") for n in names)
    except zipfile.BadZipFile:
        return False


def _pdf_text_stats(blob: bytes, *, chars_per_page: int = 1800) -> tuple[int, float, list[float]]:
    """Return (pages, text_ratio, per_page_ratios). text_ratio in [0,1]."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(blob))
    pages = len(reader.pages)
    if pages == 0:
        return 0, 0.0, []
    ratios: list[float] = []
    text_pages = 0
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001 — page-level soft fail
            text = ""
        # Heuristic: non-whitespace chars vs a soft expected budget.
        chars = len("".join(text.split()))
        ratio = min(1.0, chars / float(chars_per_page))
        ratios.append(ratio)
        if chars > 40:
            text_pages += 1
    text_ratio = text_pages / pages if pages else 0.0
    return pages, text_ratio, ratios


def probe_bytes(ing: IngestResult, *, chars_per_page: int = 1800) -> Probe:
    blob = ing.blob
    pages = 0
    text_ratio = 0.0
    image_ratio = 0.0
    page_ratios: list[float] = []
    language = "zh"
    columns = 1

    if _is_docx(blob):
        pages = 1  # page count refined at parse; DOCX is logical
        text_ratio = 1.0
        page_ratios = [1.0]
    elif _is_ofd(blob):
        pages = 1
        text_ratio = 0.9
        page_ratios = [0.9]
    elif blob.startswith(b"%PDF"):
        pages, text_ratio, page_ratios = _pdf_text_stats(
            blob, chars_per_page=chars_per_page
        )
        image_ratio = max(0.0, 1.0 - text_ratio)
    elif ing.magic in {"jpeg", "png"} or ing.suffix in _IMAGE_SUFFIXES:
        pages = 1
        text_ratio = 0.0
        image_ratio = 1.0
        page_ratios = [0.0]
    elif (
        ing.suffix in _PLAIN_SUFFIXES
        or ing.suffix in _HTML_SUFFIXES
        or ing.suffix == "rtf"
        or ing.magic in {"rtf", "html"}
    ):
        pages = 1
        text_ratio = 1.0
        page_ratios = [1.0]
    elif ing.suffix == "doc" or ing.magic == "ole":
        pages = 1
        text_ratio = 0.5
        page_ratios = [0.5]

    return Probe(
        suffix=ing.suffix,
        magic=ing.magic,
        encrypted=False,
        pages=pages,
        text_ratio=round(text_ratio, 4),
        image_ratio=round(image_ratio, 4),
        dpi=0,
        skew_deg=0.0,
        table_density=0.0,
        columns=columns,
        language=language,
        size_mb=ing.size_mb,
        page_ratios=[round(r, 4) for r in page_ratios],
    )


def _route_id(probe: Probe, adapter_chain: list[str]) -> str:
    material = sha256_hex(
        ("|".join(adapter_chain) + "|" + str(probe.to_dict())).encode("utf-8")
    )
    return "r_" + material[:8]


def _ocr_engine(route_settings: Any | None) -> str:
    if route_settings is None:
        return "auto"
    return str(getattr(route_settings, "ocr_engine", "auto") or "auto")


def _span_map(kinds: list[str]) -> dict[str, str]:
    """Collapse contiguous same-kind page lists into span keys like 1-3."""
    if not kinds:
        return {}
    out: dict[str, str] = {}
    start = 1
    cur = kinds[0]
    for i, kind in enumerate(kinds[1:], start=2):
        if kind == cur:
            continue
        out[f"{start}-{i - 1}"] = cur
        start = i
        cur = kind
    out[f"{start}-{len(kinds)}"] = cur
    return out


def _mixed_page_routes(
    page_ratios: list[float],
    *,
    pages: int,
    pdf_text_min: float,
) -> dict[str, str]:
    ratios = list(page_ratios)
    if len(ratios) < pages:
        ratios.extend([0.0] * (pages - len(ratios)))
    kinds = ["ocr" if r < pdf_text_min else "text" for r in ratios[:pages]]
    if not any(k == "ocr" for k in kinds):
        # Ensure at least one OCR page when overall path is mixed.
        kinds[-1] = "ocr"
    if not any(k == "text" for k in kinds):
        kinds[0] = "text"
    return _span_map(kinds)


def build_route(
    ing: IngestResult,
    probe: Probe | None = None,
    *,
    route_settings: Any | None = None,
) -> RoutePlan:
    pdf_text_full = 0.80
    pdf_text_min = 0.05
    chars_per_page = 1800
    max_pages = 800
    if route_settings is not None:
        pdf_text_full = float(route_settings.pdf_text_full)
        pdf_text_min = float(route_settings.pdf_text_min)
        chars_per_page = int(route_settings.chars_per_page)
        max_pages = int(getattr(route_settings, "max_pages", 800))

    probe = probe or probe_bytes(ing, chars_per_page=chars_per_page)
    if probe.pages > max_pages:
        raise RejectError(
            ReasonCode.TOO_LARGE,
            f"page count {probe.pages} exceeds route.max_pages={max_pages}",
        )

    explain: list[str] = []
    expected_warnings: list[str] = []
    fallbacks: list[dict[str, Any]] = []
    page_routes: dict[str, str] = {}
    adapter_chain: list[str]
    tier: Tier

    blob = ing.blob
    ocr_engine = _ocr_engine(route_settings).lower()

    if _is_docx(blob):
        adapter_chain = ["docx_ooxml"]
        page_routes = {"1-end": "docx"}
        tier = "A"
        explain.append(f"{ReasonCode.ROUTE_DOCX.value}: PK + word/document.xml")
    elif _is_ofd(blob):
        adapter_chain = ["ofd_xml"]
        page_routes = {"1-end": "ofd"}
        tier = "A"
        explain.append(f"{ReasonCode.ROUTE_OFD.value}: PK + OFD.xml")
    elif blob.startswith(b"%PDF"):
        tr = probe.text_ratio
        pages = max(probe.pages, 1)
        if tr >= pdf_text_full:
            adapter_chain = ["pdf_text"]
            page_routes = {f"1-{pages}": "text"}
            tier = "A" if tr >= 0.95 else "B"
            explain.append(f"{ReasonCode.ROUTE_PDF_TEXT.value}: text_ratio={tr}")
        elif tr >= pdf_text_min:
            adapter_chain = ["pdf_text", "pdf_render", "ocr_planned"]
            page_routes = _mixed_page_routes(
                probe.page_ratios, pages=pages, pdf_text_min=pdf_text_min
            )
            tier = "B"
            if ocr_engine in {"none", "stub", "off", "false"}:
                expected_warnings.append("ocr_not_executed")
            else:
                expected_warnings.append("ocr_planned")
            explain.append(
                f"{ReasonCode.ROUTE_PDF_MIXED.value}: text_ratio={tr}; OCR pages planned"
            )
        else:
            adapter_chain = ["pdf_render", "ocr_planned"]
            page_routes = {f"1-{pages}": "ocr"}
            tier = "C"
            if ocr_engine in {"none", "stub", "off", "false"}:
                expected_warnings.append("ocr_not_executed")
            else:
                expected_warnings.append("ocr_planned")
            explain.append(
                f"{ReasonCode.ROUTE_PDF_OCR.value}: text_ratio={tr}; full OCR planned"
            )
    elif ing.magic in {"jpeg", "png"} or ing.suffix in _IMAGE_SUFFIXES:
        adapter_chain = ["image_ocr_planned"]
        page_routes = {"1-1": "ocr"}
        tier = "C"
        if ocr_engine in {"none", "stub", "off", "false"}:
            expected_warnings.append("ocr_not_executed")
        else:
            expected_warnings.append("ocr_planned")
        explain.append(f"{ReasonCode.ROUTE_IMAGE.value}: image OCR planned")
    elif ing.suffix in _PLAIN_SUFFIXES:
        adapter_chain = ["plain_text"]
        kind = "markdown" if ing.suffix in {"md", "markdown"} else "text"
        page_routes = {"1-end": kind}
        tier = "A"
        explain.append(f"{ReasonCode.ROUTE_PLAIN.value}: suffix={ing.suffix}")
    elif ing.suffix in _HTML_SUFFIXES or ing.magic == "html":
        adapter_chain = ["html_dom"]
        page_routes = {"1-end": "html"}
        tier = "A"
        explain.append(f"{ReasonCode.ROUTE_HTML.value}: HTML DOM extract")
    elif ing.suffix == "rtf" or ing.magic == "rtf":
        adapter_chain = ["rtf_text"]
        page_routes = {"1-end": "rtf"}
        tier = "A"
        explain.append(f"{ReasonCode.ROUTE_RTF.value}: RTF text extract")
    elif ing.suffix == "doc" or ing.magic == "ole":
        # Optional LO convert; silent OLE fallback when unavailable.
        adapter_chain = ["doc_legacy"]
        page_routes = {"1-end": "doc"}
        tier = "B"
        explain.append(
            f"{ReasonCode.ROUTE_DOC.value}: legacy .doc (convert if available, else OLE text)"
        )
    else:
        raise RejectError(
            ReasonCode.UNSUPPORTED_FORMAT,
            f"unsupported format magic={ing.magic!r} suffix={ing.suffix!r}",
        )

    return RoutePlan(
        route_id=_route_id(probe, adapter_chain),
        adapter_chain=adapter_chain,
        page_routes=page_routes,
        tier=tier,
        expected_warnings=expected_warnings,
        probe=probe.to_dict(),
        fallbacks=fallbacks,
        explain=explain,
    )
