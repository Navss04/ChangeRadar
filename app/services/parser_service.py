"""Python AST-based code parser for extracting symbols and function calls."""

import ast
import logging
import textwrap
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class ParsedSymbol:
    """Represents a single parsed symbol from a Python source file."""

    name: str
    symbol_type: str           # "function", "class", "method", "import"
    start_line: int
    end_line: int
    signature: Optional[str]
    docstring: Optional[str]
    source_code: str
    parent_class: Optional[str] = None   # only set for methods


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Build a human-readable def signature from an AST function node."""
    args = ast.unparse(node.args) if hasattr(ast, "unparse") else "<args>"
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    return f"{prefix} {node.name}({args})"


def _get_source(source_lines: list[str], node: ast.AST) -> str:
    """Extract the source lines for a given AST node."""
    start = node.lineno - 1       # type: ignore[attr-defined]
    end = node.end_lineno         # type: ignore[attr-defined]
    segment = "".join(source_lines[start:end])
    return textwrap.dedent(segment)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def parse_python_source(source: str, filename: str = "<string>") -> list[ParsedSymbol]:
    """Parse Python source code from a string into a list of ParsedSymbol objects.

    Recursively extracts functions, classes, methods, inner/nested functions,
    nested classes, and imports. Robust to syntax and encoding errors.
    """
    try:
        tree = ast.parse(source, filename=filename)
    except (SyntaxError, ValueError) as exc:
        logger.warning("Syntax or parse error in %s: %s", filename, exc)
        return []

    source_lines = source.splitlines(keepends=True)
    symbols: list[ParsedSymbol] = []

    def walk_scope(parent_node: ast.AST, current_class: str | None = None) -> None:
        for node in ast.iter_child_nodes(parent_node):
            # ---- Imports ---------------------------------------------------
            if isinstance(node, ast.Import):
                for alias in node.names:
                    symbols.append(
                        ParsedSymbol(
                            name=alias.name,
                            symbol_type="import",
                            start_line=node.lineno,
                            end_line=node.end_lineno or node.lineno,
                            signature=None,
                            docstring=None,
                            source_code=_get_source(source_lines, node),
                        )
                    )

            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                for alias in node.names:
                    full_name = f"{module}.{alias.name}" if module else alias.name
                    symbols.append(
                        ParsedSymbol(
                            name=full_name,
                            symbol_type="import",
                            start_line=node.lineno,
                            end_line=node.end_lineno or node.lineno,
                            signature=None,
                            docstring=None,
                            source_code=_get_source(source_lines, node),
                        )
                    )

            # ---- Classes (and nested classes) ------------------------------
            elif isinstance(node, ast.ClassDef):
                full_cls_name = f"{current_class}.{node.name}" if current_class else node.name
                symbols.append(
                    ParsedSymbol(
                        name=node.name,
                        symbol_type="class",
                        start_line=node.lineno,
                        end_line=node.end_lineno or node.lineno,
                        signature=f"class {node.name}",
                        docstring=ast.get_docstring(node),
                        source_code=_get_source(source_lines, node),
                        parent_class=current_class,
                    )
                )
                walk_scope(node, current_class=full_cls_name)

            # ---- Functions and Methods (including nested) ------------------
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                sym_type = "method" if current_class else "function"
                symbols.append(
                    ParsedSymbol(
                        name=node.name,
                        symbol_type=sym_type,
                        start_line=node.lineno,
                        end_line=node.end_lineno or node.lineno,
                        signature=_build_signature(node),
                        docstring=ast.get_docstring(node),
                        source_code=_get_source(source_lines, node),
                        parent_class=current_class,
                    )
                )
                walk_scope(node, current_class=current_class)

    walk_scope(tree)
    return symbols


def parse_python_file(file_path: str) -> list[ParsedSymbol]:
    """Parse a Python file and return a list of ParsedSymbol objects.

    Recursively extracts functions, classes, methods, inner/nested functions,
    nested classes, and imports. Robust to syntax and encoding errors.
    """
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as fh:
            source = fh.read()
    except OSError as exc:
        logger.warning("Cannot read %s: %s", file_path, exc)
        return []

    return parse_python_source(source, filename=file_path)


def extract_all_calls_in_file(file_path: str) -> dict[str, list[str]]:
    """Return a mapping of function_name -> list of called function names for all functions in file."""
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as fh:
            source = fh.read()
    except OSError as exc:
        logger.warning("Cannot read %s: %s", file_path, exc)
        return {}

    try:
        tree = ast.parse(source, filename=file_path)
    except (SyntaxError, ValueError) as exc:
        logger.warning("Syntax error in %s: %s", file_path, exc)
        return {}

    all_calls: dict[str, list[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            called: list[str] = []
            seen: set[str] = set()
            for child in ast.walk(node):
                if isinstance(child, ast.Call):
                    func = child.func
                    name = None
                    if isinstance(func, ast.Name):
                        name = func.id
                    elif isinstance(func, ast.Attribute):
                        name = func.attr
                    if name and name not in seen:
                        seen.add(name)
                        called.append(name)
            all_calls[node.name] = called

    return all_calls


def extract_function_calls(file_path: str, function_name: str) -> list[str]:
    """Return a deduplicated list of function names called inside *function_name*.

    Both plain calls (``foo()``) and attribute calls (``obj.method()``) are
    included; the attribute form returns only the attribute name, not the
    object (e.g. ``obj.method()`` → ``"method"``).
    """
    return extract_all_calls_in_file(file_path).get(function_name, [])
