"""Python AST-based code parser for extracting symbols and function calls."""

import ast
import logging
import textwrap
from dataclasses import dataclass, field
from typing import Any, Optional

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


def extract_imports_and_calls(source: str, filename: str = "<string>") -> dict[str, Any]:
    """Extract both imports and function/method call sites with caller context.

    Returns:
        {
            "imports": {alias: {"module": str, "name": str, "full": str}},
            "calls_by_symbol": {symbol_key: [{"target": str, "attribute": str | None, "line": int}]}
        }
    """
    try:
        tree = ast.parse(source, filename=filename)
    except (SyntaxError, ValueError) as exc:
        logger.warning("Syntax error in %s: %s", filename, exc)
        return {"imports": {}, "calls_by_symbol": {}}

    imports: dict[str, dict[str, str]] = {}
    calls_by_symbol: dict[str, list[dict[str, Any]]] = {}

    # 1. Collect all import statements
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                asname = alias.asname or alias.name
                imports[asname] = {
                    "module": alias.name,
                    "name": alias.name,
                    "full": alias.name,
                }
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for alias in node.names:
                asname = alias.asname or alias.name
                full_tgt = f"{mod}.{alias.name}" if mod else alias.name
                imports[asname] = {
                    "module": mod,
                    "name": alias.name,
                    "full": full_tgt,
                }

    # 2. Walk functions and methods with scope tracking
    def walk_calls(parent_node: ast.AST, current_class: str | None = None) -> None:
        for node in ast.iter_child_nodes(parent_node):
            if isinstance(node, ast.ClassDef):
                full_cls = f"{current_class}.{node.name}" if current_class else node.name
                walk_calls(node, current_class=full_cls)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                symbol_key = f"{current_class}.{node.name}" if current_class else node.name
                calls: list[dict[str, Any]] = []
                seen_call_keys: set[tuple[str, int]] = set()

                for child in ast.walk(node):
                    if isinstance(child, ast.Call):
                        target_name = None
                        attr_name = None
                        func_node = child.func

                        if isinstance(func_node, ast.Name):
                            target_name = func_node.id
                        elif isinstance(func_node, ast.Attribute):
                            attr_name = func_node.attr
                            target_name = func_node.attr
                            # If value is a simple Name like calc.add, capture receiver
                            if isinstance(func_node.value, ast.Name):
                                receiver = func_node.value.id
                                target_name = f"{receiver}.{attr_name}"

                        if target_name:
                            lineno = getattr(child, "lineno", node.lineno)
                            call_sig = (target_name, lineno)
                            if call_sig not in seen_call_keys:
                                seen_call_keys.add(call_sig)
                                calls.append({
                                    "target": target_name,
                                    "attribute": attr_name,
                                    "line": lineno,
                                })

                calls_by_symbol[symbol_key] = calls
                # Support plain function name lookup as well
                if current_class and node.name not in calls_by_symbol:
                    calls_by_symbol[node.name] = calls

                walk_calls(node, current_class=current_class)

    walk_calls(tree)
    return {"imports": imports, "calls_by_symbol": calls_by_symbol}


def diff_python_symbols(
    base_source: str | None,
    head_source: str | None,
    file_path: str,
    line_ranges: list[tuple[int, int]] | None = None,
) -> list[dict[str, Any]]:
    """Accurately identify added, deleted, and modified functions, classes, and methods.

    Compares AST symbol structures between base and head source versions, correlating
    line ranges from git diffs with innermost modified methods and classes.
    """
    base_syms = parse_python_source(base_source, filename=file_path) if base_source is not None else []
    head_syms = parse_python_source(head_source, filename=file_path) if head_source is not None else []

    # Filter out pure import symbols for changed symbol reporting
    base_syms = [s for s in base_syms if s.symbol_type in ("function", "method", "class")]
    head_syms = [s for s in head_syms if s.symbol_type in ("function", "method", "class")]

    # Build key -> ParsedSymbol
    def symbol_key(s: ParsedSymbol) -> str:
        if s.parent_class:
            return f"{s.parent_class}.{s.name}"
        return s.name

    base_map = {symbol_key(s): s for s in base_syms}
    head_map = {symbol_key(s): s for s in head_syms}

    results: list[dict[str, Any]] = []

    # 1. Added symbols (present in head, absent in base)
    for key, h_sym in head_map.items():
        if key not in base_map:
            is_pub = not h_sym.name.startswith("_") or h_sym.name in ("__init__", "__call__")
            results.append({
                "id": f"{file_path}::{key}",
                "name": h_sym.name,
                "qualified_name": key,
                "file_path": file_path,
                "symbol_type": h_sym.symbol_type,
                "change_type": "added",
                "parent_class": h_sym.parent_class,
                "start_line": h_sym.start_line,
                "end_line": h_sym.end_line,
                "signature": h_sym.signature or "",
                "signature_changed": False,
                "is_public": is_pub,
                "explanation": f"New {h_sym.symbol_type} '{key}' added in {file_path}.",
            })

    # 2. Deleted symbols (present in base, absent in head)
    for key, b_sym in base_map.items():
        if key not in head_map:
            is_pub = not b_sym.name.startswith("_") or b_sym.name in ("__init__", "__call__")
            results.append({
                "id": f"{file_path}::{key}",
                "name": b_sym.name,
                "qualified_name": key,
                "file_path": file_path,
                "symbol_type": b_sym.symbol_type,
                "change_type": "deleted",
                "parent_class": b_sym.parent_class,
                "start_line": b_sym.start_line,
                "end_line": b_sym.end_line,
                "signature": b_sym.signature or "",
                "signature_changed": False,
                "is_public": is_pub,
                "explanation": f"{b_sym.symbol_type.capitalize()} '{key}' deleted from {file_path}.",
            })

    # 3. Modified symbols (present in both base and head)
    ranges = line_ranges or []
    for key, h_sym in head_map.items():
        if key not in base_map:
            continue
        b_sym = base_map[key]

        # Check line overlap if line_ranges provided
        overlaps = False
        if ranges:
            for start, end in ranges:
                if h_sym.start_line <= end and h_sym.end_line >= start:
                    overlaps = True
                    break
        else:
            # If no line ranges provided, check text or signature difference
            overlaps = (h_sym.source_code.strip() != b_sym.source_code.strip())

        sig_changed = (h_sym.signature != b_sym.signature)
        body_changed = (h_sym.source_code.strip() != b_sym.source_code.strip())

        if overlaps or sig_changed or body_changed:
            is_pub = not h_sym.name.startswith("_") or h_sym.name in ("__init__", "__call__")
            results.append({
                "id": f"{file_path}::{key}",
                "name": h_sym.name,
                "qualified_name": key,
                "file_path": file_path,
                "symbol_type": h_sym.symbol_type,
                "change_type": "modified",
                "parent_class": h_sym.parent_class,
                "start_line": h_sym.start_line,
                "end_line": h_sym.end_line,
                "signature": h_sym.signature or "",
                "signature_changed": sig_changed,
                "is_public": is_pub,
                "explanation": (
                    f"Signature altered: {h_sym.signature}" if sig_changed
                    else f"{h_sym.symbol_type.capitalize()} '{key}' implementation modified."
                ),
            })

    # Disambiguate classes vs methods:
    # If a class is marked modified solely because one of its inner methods was modified,
    # avoid reporting the enclosing class unless lines outside its methods were modified.
    modified_method_keys = {
        s["qualified_name"] for s in results
        if s["symbol_type"] == "method" and s["change_type"] == "modified"
    }

    final_results: list[dict[str, Any]] = []
    for s in results:
        if s["symbol_type"] == "class" and s["change_type"] == "modified":
            cls_name = s["name"]
            has_modified_method = any(k.startswith(f"{cls_name}.") for k in modified_method_keys)
            # Check if diff hit lines outside inner methods
            if ranges and has_modified_method:
                # Find inner methods in head
                inner_methods = [
                    h for h in head_syms
                    if h.symbol_type == "method" and h.parent_class == cls_name
                ]
                method_line_spans = [(m.start_line, m.end_line) for m in inner_methods]
                outside_lines_modified = False
                for r_start, r_end in ranges:
                    if s["start_line"] <= r_end and s["end_line"] >= r_start:
                        # Check if any modified line is not within an inner method
                        for line in range(max(s["start_line"], r_start), min(s["end_line"], r_end) + 1):
                            if not any(m_start <= line <= m_end for m_start, m_end in method_line_spans):
                                outside_lines_modified = True
                                break
                    if outside_lines_modified:
                        break
                if not outside_lines_modified:
                    continue  # Class body itself wasn't changed; its method was

        final_results.append(s)

    return final_results


def extract_function_calls(file_path: str, function_name: str) -> list[str]:
    """Return a deduplicated list of function names called inside *function_name*.

    Both plain calls (``foo()``) and attribute calls (``obj.method()``) are
    included; the attribute form returns only the attribute name, not the
    object (e.g. ``obj.method()`` → ``"method"``).
    """
    return extract_all_calls_in_file(file_path).get(function_name, [])


