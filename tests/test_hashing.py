"""Canonical JSON + package hash stability."""

from __future__ import annotations

from contractpack.hashing import (
    cache_key,
    canonical_dumps,
    doc_id_from_blob,
    package_hash,
    package_id_from_hash,
    page_id,
)


def test_canonical_key_order_irrelevant() -> None:
    a = {"b": 1, "a": {"y": 2, "x": 3}}
    b = {"a": {"x": 3, "y": 2}, "b": 1}
    assert canonical_dumps(a) == canonical_dumps(b)
    assert package_hash({"package_version": "cp/1.0", **a}) == package_hash(
        {"package_version": "cp/1.0", **b}
    )


def test_volatile_timestamps_stripped() -> None:
    base = {
        "package_version": "cp/1.0",
        "run": {"run_id": "run_1", "started_at": "t1", "finished_at": "t2"},
        "document": {"doc_id": "doc_x"},
    }
    other = {
        "package_version": "cp/1.0",
        "run": {"run_id": "run_1", "started_at": "t9", "finished_at": "t9"},
        "document": {"doc_id": "doc_x"},
    }
    assert package_hash(base) == package_hash(other)


def test_doc_and_package_ids() -> None:
    doc = doc_id_from_blob(b"hello")
    assert doc.startswith("doc_")
    assert len(doc) == 4 + 26
    ph = package_hash({"a": 1})
    pid = package_id_from_hash(ph)
    assert pid.startswith("pkg_")
    assert len(pid) == 4 + 26


def test_page_id_changes_with_ocr_ver() -> None:
    blob = b"%PDF-1.4 sample"
    a = page_id(blob, 1, "p0.1.0", "none")
    b = page_id(blob, 1, "p0.1.0", "paddle-0.9")
    assert a != b


def test_cache_key_includes_versions() -> None:
    k1 = cache_key(
        doc_id="doc_a",
        parser="p1",
        ocr_model="none",
        rules="r1",
        structure="s1",
        prompt="pr1",
        schema="cp/1.0",
    )
    k2 = cache_key(
        doc_id="doc_a",
        parser="p1",
        ocr_model="ocr2",
        rules="r1",
        structure="s1",
        prompt="pr1",
        schema="cp/1.0",
    )
    assert k1 != k2
