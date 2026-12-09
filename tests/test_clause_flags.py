"""Title-only parent clause detection."""

from __future__ import annotations

from contractpack.clause_flags import is_title_only_parent, strip_heading_prefix
from contractpack.models.types import Clause


def test_title_only_parent_with_children() -> None:
    c = Clause(
        key="5",
        uid="c5",
        text="5 价款、报酬及支付方式",
        spans=[],
        number="5",
        title="价款、报酬及支付方式",
        children=["5.1", "5.2"],
        level=1,
    )
    assert is_title_only_parent(c) is True


def test_title_only_digit_dot_separator() -> None:
    """S3 digit_dot headings look like ``5. 标题`` after _split_title."""
    assert is_title_only_parent(
        {
            "key": "5",
            "number": "5",
            "title": "价款、报酬及支付方式",
            "text": "5. 价款、报酬及支付方式",
            "children": ["5.1"],
        }
    )


def test_title_only_ideographic_comma_separator() -> None:
    assert is_title_only_parent(
        {
            "key": "5",
            "number": "5",
            "title": "价款",
            "text": "5、价款",
            "children": ["5.1"],
        }
    )


def test_parent_with_body_is_not_title_only() -> None:
    c = Clause(
        key="5",
        uid="c5",
        text="5. 价款\n双方约定如下：支付分三期。",
        spans=[],
        number="5",
        title="价款",
        children=["5.1"],
        level=1,
    )
    assert is_title_only_parent(c) is False


def test_leaf_empty_body_not_skipped_as_title_only_parent() -> None:
    c = Clause(
        key="5.9",
        uid="c59",
        text="5.9 其他",
        spans=[],
        number="5.9",
        title="其他",
        children=[],
        level=2,
    )
    assert is_title_only_parent(c) is False


def test_number_boundary_does_not_match_prefix_of_longer_number() -> None:
    body = strip_heading_prefix(
        "10. 延期付款",
        number="1",
        title="延期付款",
    )
    assert body.startswith("10")


def test_dict_clause_supported() -> None:
    assert is_title_only_parent(
        {
            "key": "1",
            "number": "1",
            "title": "定义",
            "text": "1 定义",
            "children": ["1.1"],
        }
    )


def test_strip_heading_prefix_removes_number_title() -> None:
    body = strip_heading_prefix(
        "5. 价款、报酬及支付方式\n支付分三期。",
        number="5",
        title="价款、报酬及支付方式",
    )
    assert "支付分三期" in body
    assert not body.lstrip().startswith("5")
