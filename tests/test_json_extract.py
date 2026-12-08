"""JSON extraction helpers for model adapters."""

from contractpack.models.json_extract import extract_json


def test_extract_plain_json() -> None:
    assert extract_json('{"is_heading": true, "level": 1}') == {"is_heading": True, "level": 1}


def test_extract_fenced_and_thinking() -> None:
    text = """<think>reasoning</think>
```json
{"is_heading": false, "level": 0}
```
"""
    assert extract_json(text) == {"is_heading": False, "level": 0}


def test_extract_embedded_object() -> None:
    text = "Sure:\n{\"ok\": 1}\nThanks"
    assert extract_json(text) == {"ok": 1}
