"""S0–S2 + package verify integration tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from contractpack.cli import main
from contractpack.engine import Engine, run_to_dir
from contractpack.errors import RejectError
from contractpack.hashing import package_hash
from contractpack.s2_parse.pdf_text import parse_pdf_text

FIXTURES = Path(__file__).parent / "fixtures"


def test_run_docx(tmp_path: Path) -> None:
    pkg = run_to_dir(FIXTURES / "sample.docx", tmp_path)
    assert pkg["package_version"] == "cp/1.0"
    assert pkg["document"]["format"] == "docx"
    assert pkg["document"]["quality"]["tier"] == "A"
    assert len(pkg["blocks"]) >= 3
    assert len(pkg["clauses"]) >= 1  # S3 structure enabled by default
    assert (tmp_path / "contract-package.json").is_file()
    Engine().verify(pkg)


def test_run_pdf_text(tmp_path: Path) -> None:
    pkg = run_to_dir(FIXTURES / "sample_text.pdf", tmp_path)
    assert pkg["document"]["format"] == "pdf"
    assert pkg["document"]["pages"] >= 1
    assert len(pkg["blocks"]) >= 1
    Engine().verify(tmp_path)


def test_package_hash_stable_across_key_order(tmp_path: Path) -> None:
    pkg = run_to_dir(FIXTURES / "sample.docx", tmp_path)
    h1 = package_hash(pkg)
    # Re-serialize via json roundtrip (key order may change).
    roundtrip = json.loads(json.dumps(pkg, sort_keys=False))
    h2 = package_hash(roundtrip)
    assert h1 == h2
    assert h1 == pkg["package_hash"]


def test_route_explain_cli(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["route", str(FIXTURES / "sample.docx"), "--explain"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["tier"] == "A"
    assert "docx_ooxml" in out["adapter_chain"]
    assert out.get("explain")


def test_cli_run_and_verify(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", str(FIXTURES / "sample.docx"), "--out", str(tmp_path)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["ok"] is True
    assert main(["verify", str(tmp_path)]) == 0
    verify = json.loads(capsys.readouterr().out)
    assert verify["ok"] is True


def test_partial_page_half_blank(tmp_path: Path) -> None:
    pdf = tmp_path / "half_blank.pdf"
    c = canvas.Canvas(str(pdf), pagesize=A4)
    # Very sparse page → low coverage / partial.
    t = c.beginText(72, 800)
    t.textLine("sparse")
    c.drawText(t)
    c.showPage()
    c.save()

    pages, blocks = parse_pdf_text(pdf.read_bytes())
    assert pages[0].status == "partial"
    assert pages[0].coverage < 0.9
    assert blocks  # still keep the sparse text


def test_trace_missing_clause_errors() -> None:
    eng = Engine()
    with pytest.raises(RejectError):
        eng.trace({"clauses": []}, clause_key="1")
