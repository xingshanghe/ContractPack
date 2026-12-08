"""Dataclasses for the W1 pipeline and Contract Package skeleton."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

PIPELINE_VERSION = "0.1.0"
PARSER_VER = "p0.1.0"
ROUTER_VER = "r0.1.0"
STRUCTURE_VER = "s0.0.0"  # bumped to s0.1.0 at runtime when S3 runs
STRUCTURE_VER_S3 = "s0.1.0"
EXTRACT_VER = "e0.0.0"
EXTRACT_VER_S4 = "e0.1.0"
RELATIONS_VER_S5 = "rel0.1.0"
UNITS_VER_S6 = "u0.1.0"
OCR_VER = "none"
SCHEMA_VER = "cp/1.0"


def versions_w1() -> dict[str, str]:
    return {
        "router": ROUTER_VER,
        "parser": PARSER_VER,
        "ocr": OCR_VER,
        "structure": STRUCTURE_VER,
        "extract": EXTRACT_VER,
        "schema": SCHEMA_VER,
        "pipeline": PIPELINE_VERSION,
    }


PageStatus = Literal["ok", "partial", "failed"]
Tier = Literal["A", "B", "C"]


@dataclass
class Probe:
    suffix: str
    magic: str
    encrypted: bool
    pages: int
    text_ratio: float
    image_ratio: float
    dpi: int
    skew_deg: float
    table_density: float
    columns: int
    language: str
    size_mb: float
    page_ratios: list[float] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RoutePlan:
    route_id: str
    adapter_chain: list[str]
    page_routes: dict[str, str]
    tier: Tier
    expected_warnings: list[str] = field(default_factory=list)
    probe: dict[str, Any] = field(default_factory=dict)
    fallbacks: list[dict[str, Any]] = field(default_factory=list)
    explain: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "route_id": self.route_id,
            "adapter_chain": list(self.adapter_chain),
            "page_routes": dict(self.page_routes),
            "tier": self.tier,
            "expected_warnings": list(self.expected_warnings),
            "probe": dict(self.probe),
            "fallbacks": list(self.fallbacks),
            "explain": list(self.explain),
        }


@dataclass
class Page:
    no: int
    width: float
    height: float
    status: PageStatus
    adapter: str
    coverage: float = 1.0
    page_id: str = ""
    reason_code: str = "page_ok"
    ocr_conf: float | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "page": self.no,
            "width": self.width,
            "height": self.height,
            "status": self.status,
            "coverage": self.coverage,
            "adapter": self.adapter,
            "page_id": self.page_id,
            "reason_code": self.reason_code,
        }
        return d


@dataclass
class Block:
    id: str
    page: int
    type: str
    text: str
    order: int
    bbox: list[float] | None = None
    style: dict[str, Any] = field(default_factory=dict)
    char_span: list[int] | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.id,
            "page": self.page,
            "type": self.type,
            "text": self.text,
            "order": self.order,
            "style": dict(self.style),
        }
        if self.bbox is not None:
            d["bbox"] = list(self.bbox)
        if self.char_span is not None:
            d["char_span"] = list(self.char_span)
        return d


@dataclass
class Clause:
    key: str
    uid: str
    text: str
    spans: list[dict[str, Any]]
    path: list[str] = field(default_factory=list)
    level: int = 0
    number: str = ""
    title: str = ""
    normalized: str = ""
    norm_ops: list[dict[str, Any]] = field(default_factory=list)
    type: str = "other"
    parent: str | None = None
    children: list[str] = field(default_factory=list)
    confidence: float = 0.0
    source: str = "rule"
    fingerprint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Table:
    id: str
    page: int
    rows: list[list[str]] = field(default_factory=list)
    cells: list[dict[str, Any]] = field(default_factory=list)
    bbox: list[float] | None = None
    header_rows: int = 0
    merged: list[dict[str, Any]] = field(default_factory=list)
    cross_page: bool = False
    table_group_id: str | None = None
    continuation_of: str | None = None
    confidence: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if d.get("bbox") is None:
            d.pop("bbox", None)
        return d


@dataclass
class Slot:
    id: str
    clause: str
    name: str
    value: str
    normalized: Any = None
    norm_ops: list[dict[str, Any]] = field(default_factory=list)
    span: dict[str, Any] | None = None
    confidence: float = 0.0
    source: str = "rule"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Edge:
    from_: str
    to: str | None
    type: str
    text: str = ""
    confidence: float = 0.0
    resolved_to: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "from": self.from_,
            "to": self.to,
            "type": self.type,
            "text": self.text,
            "confidence": self.confidence,
            "resolved_to": self.resolved_to,
        }


@dataclass
class Unit:
    id: str
    clauses: list[str]
    tokens: int
    budget: int
    header: str = ""
    closure: list[str] = field(default_factory=list)
    closure_status: Literal["closed", "partial", "open"] = "open"
    dropped_refs: list[str] = field(default_factory=list)
    truncated_at: str | None = None
    self_contained: bool = False
    degrade: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Document:
    doc_id: str
    source: str
    format: str
    pages: int
    quality: dict[str, Any]
    page_map: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "doc_id": self.doc_id,
            "source": self.source,
            "format": self.format,
            "pages": self.pages,
            "quality": dict(self.quality),
            "page_map": list(self.page_map),
        }


@dataclass
class RunManifest:
    run_id: str
    input_sha256: str
    pipeline: str
    route: dict[str, Any]
    versions: dict[str, Any]
    started_at: str | None = None
    finished_at: str | None = None
    replay_of: str | None = None
    config_hash: str | None = None
    model_runs: list[dict[str, Any]] | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "run_id": self.run_id,
            "input_sha256": self.input_sha256,
            "pipeline": self.pipeline,
            "route": dict(self.route),
            "versions": dict(self.versions),
        }
        if self.config_hash is not None:
            d["config_hash"] = self.config_hash
        if self.model_runs is not None:
            d["model_runs"] = list(self.model_runs)
        if self.started_at is not None:
            d["started_at"] = self.started_at
        if self.finished_at is not None:
            d["finished_at"] = self.finished_at
        if self.replay_of is not None:
            d["replay_of"] = self.replay_of
        return d


@dataclass
class Ledger:
    clauses_total: int = 0
    clauses_parsed: int = 0
    low_confidence: int = 0
    failed_pages: list[int] = field(default_factory=list)
    partial_pages: list[int] = field(default_factory=list)
    skipped_tables: int = 0
    unresolved_refs: int = 0
    unresolved_set_refs: int = 0
    dropped_refs: int = 0
    blocks_total: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ParsedDocument:
    """In-memory result of S0–S2 (before optional later stages)."""

    blob: bytes
    source: str
    doc_id: str
    input_sha256: str
    format: str
    probe: Probe
    route: RoutePlan
    pages: list[Page]
    blocks: list[Block]
    run_id: str
    started_at: str
    versions: dict[str, Any] = field(default_factory=versions_w1)
    clauses: list[Clause] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    slots: list[Slot] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    units: list[Unit] = field(default_factory=list)
    model_runs: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    config_hash: str | None = None
    models_enabled: bool = False
    doc_role: str = "contract"
