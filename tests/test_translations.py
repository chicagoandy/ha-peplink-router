"""Translation files, and the config entry unique ID helper."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / "peplink_router"
sys.path.insert(0, str(COMPONENT))

from peplink_api import router_unique_id  # noqa: E402


def test_en_json_matches_strings_json() -> None:
    """Custom integrations read only translations/<lang>.json, never strings.json.

    translations/en.json is the fallback for every language, so it must carry
    exactly what strings.json defines (copy strings.json over it after edits).
    """
    strings = json.loads((COMPONENT / "strings.json").read_text(encoding="utf-8"))
    english = json.loads((COMPONENT / "translations" / "en.json").read_text(encoding="utf-8"))
    assert english == strings


@pytest.mark.parametrize(("serial", "expected"), [
    ("1934-ABCD-5678", "1934-ABCD-5678"),
    ("  1934-abcd-5678 ", "1934-ABCD-5678"),
    ("", None),
    ("   ", None),
    (None, None),
])
def test_router_unique_id(serial, expected) -> None:
    assert router_unique_id(serial) == expected
