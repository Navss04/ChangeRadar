import pytest
from pathlib import Path
from app.services.parser_service import parse_python_file, extract_function_calls

FIXTURE_PATH = str(Path(__file__).parent / "fixtures" / "sample_module.py")


def test_parse_returns_symbols():
    symbols = parse_python_file(FIXTURE_PATH)
    assert len(symbols) > 0


def test_parse_finds_functions():
    symbols = parse_python_file(FIXTURE_PATH)
    functions = [s for s in symbols if s.symbol_type == "function"]
    names = [f.name for f in functions]
    assert "calculate_shipping" in names
    assert "create_order" in names


def test_parse_finds_class():
    symbols = parse_python_file(FIXTURE_PATH)
    classes = [s for s in symbols if s.symbol_type == "class"]
    assert any(c.name == "OrderProcessor" for c in classes)


def test_parse_finds_methods():
    symbols = parse_python_file(FIXTURE_PATH)
    methods = [s for s in symbols if s.symbol_type == "method"]
    names = [m.name for m in methods]
    assert "process" in names
    assert "validate" in names


def test_parse_finds_imports():
    symbols = parse_python_file(FIXTURE_PATH)
    imports = [s for s in symbols if s.symbol_type == "import"]
    assert len(imports) >= 2


def test_parse_line_numbers():
    symbols = parse_python_file(FIXTURE_PATH)
    for s in symbols:
        assert s.start_line >= 1
        assert s.end_line >= s.start_line


def test_extract_function_calls():
    calls = extract_function_calls(FIXTURE_PATH, "create_order")
    assert "calculate_shipping" in calls


def test_parse_docstrings():
    symbols = parse_python_file(FIXTURE_PATH)
    calc = next((s for s in symbols if s.name == "calculate_shipping"), None)
    assert calc is not None
    assert calc.docstring is not None
    assert "shipping" in calc.docstring.lower()
