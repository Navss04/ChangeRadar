"""Tests for diff parsing and line range extraction service."""

import pytest
from dataclasses import dataclass
from app.services.diff_service import parse_unified_diff, match_symbols_to_line_ranges


@dataclass
class DummySymbol:
    name: str
    start_line: int
    end_line: int


SAMPLE_DIFF = """diff --git a/src/orders/shipping.py b/src/orders/shipping.py
index 1234567..89abcdef 100644
--- a/src/orders/shipping.py
+++ b/src/orders/shipping.py
@@ -10,3 +10,5 @@ def get_base_rate():
-    return 2.0
+    multiplier = 1.25
+    return 2.0 * multiplier
@@ -25,4 +27,4 @@ def calculate_shipping(weight, distance):
-    rate = 2.5
+    rate = get_base_rate()
diff --git a/src/utils/helpers.py b/src/utils/helpers.py
index abc..def 100644
--- a/src/utils/helpers.py
+++ b/src/utils/helpers.py
@@ -50,0 +51,3 @@ def log_event(name):
+    print("Logging:", name)
+    return True
"""


def test_parse_unified_diff_files():
    parsed = parse_unified_diff(SAMPLE_DIFF)
    assert "src/orders/shipping.py" in parsed
    assert "src/utils/helpers.py" in parsed


def test_parse_unified_diff_line_ranges():
    parsed = parse_unified_diff(SAMPLE_DIFF)
    shipping_ranges = parsed["src/orders/shipping.py"]
    # Hunk 1: start 10, count 5 -> 10 to 14
    # Hunk 2: start 27, count 4 -> 27 to 30
    assert len(shipping_ranges) == 2
    assert shipping_ranges[0] == (10, 14)
    assert shipping_ranges[1] == (27, 30)

    helpers_ranges = parsed["src/utils/helpers.py"]
    assert len(helpers_ranges) == 1
    assert helpers_ranges[0] == (51, 53)


def test_match_symbols_to_line_ranges():
    symbols = [
        DummySymbol(name="unused_func", start_line=1, end_line=5),
        DummySymbol(name="get_base_rate", start_line=8, end_line=15),
        DummySymbol(name="calculate_shipping", start_line=25, end_line=35),
        DummySymbol(name="other_func", start_line=40, end_line=50),
    ]

    ranges = [(12, 13), (28, 29)]
    matched = match_symbols_to_line_ranges(symbols, ranges)
    names = [s.name for s in matched]

    assert "get_base_rate" in names
    assert "calculate_shipping" in names
    assert "unused_func" not in names
    assert "other_func" not in names


def test_parse_empty_diff():
    assert parse_unified_diff("") == {}


def test_hunk_with_single_line():
    diff = """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -10 +10 @@
-x = 1
+x = 2
"""
    parsed = parse_unified_diff(diff)
    assert "app.py" in parsed
    assert parsed["app.py"] == [(10, 10)]
