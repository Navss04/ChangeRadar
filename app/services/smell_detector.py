"""Deterministic, explainable code smell detection engine."""

import logging
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger(__name__)


def is_entry_point_or_api(
    symbol_name: str,
    file_path: str,
    parent_class: Optional[str] = None,
    signature: Optional[str] = None,
) -> bool:
    """Check if a symbol is a valid framework entry point, test, or public API."""
    fp_lower = file_path.lower()

    # 1. Tests are entry points invoked by runners
    if "test" in fp_lower or symbol_name.startswith("test_") or symbol_name.startswith("Test"):
        return True

    # 2. Main functions / standard runtime entry points
    if symbol_name in ("main", "run", "handler", "init", "__init__"):
        return True

    # 3. Magic dunder methods in Python
    if symbol_name.startswith("__") and symbol_name.endswith("__"):
        return True

    # 4. Framework route handlers (Next.js, FastAPI, Flask, Express, Spring)
    if any(fp_lower.endswith(ext) for ext in ("/page.tsx", "/page.jsx", "/route.ts", "/route.js")):
        return True
    if any(seg in fp_lower for seg in ("/endpoints/", "/routes/", "/controllers/", "/api/")):
        # API route handlers are invoked via HTTP endpoints
        return True

    # 5. Exported Go functions (capitalized name)
    if fp_lower.endswith(".go") and symbol_name and symbol_name[0].isupper():
        return True

    # 6. React Component names in TSX/JSX (capitalized PascalCase)
    if any(fp_lower.endswith(ext) for ext in (".tsx", ".jsx")) and symbol_name and symbol_name[0].isupper():
        return True

    # 7. Standard lifecycle or interface methods
    if symbol_name in ("setUp", "tearDown", "close", "start", "stop", "render", "toString"):
        return True

    return False


def detect_code_smells(
    symbols: List[Any],
    dependencies: List[Any],
    symbol_complexities: Dict[str, Dict[str, Any]],
    module_coupling: Dict[str, Dict[str, Any]],
    circular_dependencies: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Detect explainable code quality smells deterministically across all symbols and modules."""
    smells: List[Dict[str, Any]] = []

    # Map call dependencies for dead-code / connectivity analysis
    callee_ids_with_callers: Set[str] = {
        getattr(d, "callee_id", "")
        for d in dependencies
        if getattr(d, "dependency_type", "") == "calls"
    }

    # Group methods by parent class
    class_methods: Dict[Tuple[str, str], List[Any]] = {}  # (file_path, class_name) -> list of methods
    for s in symbols:
        fp = getattr(s, "file_path", "")
        parent = getattr(s, "parent_class", None)
        if parent and getattr(s, "symbol_type", "") == "method":
            class_methods.setdefault((fp, parent), []).append(s)

    # 1. Symbol-level code smells (Complexity, parameters, nesting, size)
    for s in symbols:
        sym_id = getattr(s, "id", "")
        sym_name = getattr(s, "symbol_name", "")
        sym_type = getattr(s, "symbol_type", "")
        file_path = getattr(s, "file_path", "")
        s_line = getattr(s, "start_line", 1)
        e_line = getattr(s, "end_line", s_line)

        comp = symbol_complexities.get(sym_id, {})
        loc = comp.get("lines_count", max(1, e_line - s_line + 1))
        cyclo = comp.get("cyclomatic_complexity", 1)
        nesting = comp.get("max_nesting_depth", 0)
        params = comp.get("parameter_count", 0)

        # A. Large Class / God Class
        if sym_type == "class":
            methods = class_methods.get((file_path, sym_name), [])
            method_count = len(methods)
            if loc > 300 or method_count > 15:
                smells.append({
                    "file_path": file_path,
                    "symbol_name": sym_name,
                    "start_line": s_line,
                    "end_line": e_line,
                    "smell_type": "god_class",
                    "severity": "high",
                    "message": f"Class '{sym_name}' exceeds size threshold with {loc} lines and {method_count} methods.",
                    "evidence": {
                        "lines_count": loc,
                        "method_count": method_count,
                        "threshold_loc": 300,
                        "threshold_methods": 15,
                    },
                })

        # B. Function / Method smells
        elif sym_type in ("function", "method"):
            # Long Method
            if loc > 50:
                smells.append({
                    "file_path": file_path,
                    "symbol_name": sym_name,
                    "start_line": s_line,
                    "end_line": e_line,
                    "smell_type": "long_method",
                    "severity": "medium",
                    "message": f"Function '{sym_name}' is excessively long ({loc} lines > threshold 50).",
                    "evidence": {
                        "lines_count": loc,
                        "threshold_lines": 50,
                    },
                })

            # High Cyclomatic Complexity
            if cyclo > 10:
                severity = "high" if cyclo > 20 else "medium"
                smells.append({
                    "file_path": file_path,
                    "symbol_name": sym_name,
                    "start_line": s_line,
                    "end_line": e_line,
                    "smell_type": "high_complexity",
                    "severity": severity,
                    "message": f"Function '{sym_name}' has high cyclomatic complexity ({cyclo} > threshold 10).",
                    "evidence": {
                        "cyclomatic_complexity": cyclo,
                        "threshold": 10,
                    },
                })

            # Excessive Parameters
            if params > 5:
                smells.append({
                    "file_path": file_path,
                    "symbol_name": sym_name,
                    "start_line": s_line,
                    "end_line": e_line,
                    "smell_type": "excessive_parameters",
                    "severity": "medium",
                    "message": f"Function '{sym_name}' accepts {params} parameters (threshold: 5).",
                    "evidence": {
                        "parameter_count": params,
                        "threshold": 5,
                        "signature": getattr(s, "signature", None),
                    },
                })

            # Deep Nesting
            if nesting > 4:
                smells.append({
                    "file_path": file_path,
                    "symbol_name": sym_name,
                    "start_line": s_line,
                    "end_line": e_line,
                    "smell_type": "deep_nesting",
                    "severity": "medium",
                    "message": f"Function '{sym_name}' has maximum control structure nesting depth of {nesting} (threshold: 4).",
                    "evidence": {
                        "max_nesting_depth": nesting,
                        "threshold": 4,
                    },
                })

            # Dead Code Candidate (with full entry-point protection per user requirement)
            if sym_id not in callee_ids_with_callers:
                if not is_entry_point_or_api(sym_name, file_path, getattr(s, "parent_class", None), getattr(s, "signature", None)):
                    smells.append({
                        "file_path": file_path,
                        "symbol_name": sym_name,
                        "start_line": s_line,
                        "end_line": e_line,
                        "smell_type": "dead_code_candidate",
                        "severity": "suggestion",
                        "message": f"Symbol '{sym_name}' has no incoming call dependencies in the project and is not a known framework entry point.",
                        "evidence": {
                            "incoming_callers": 0,
                            "classification": "unreferenced_internal_symbol",
                            "confidence": "inferred",
                        },
                    })

    # 2. Module-level code smells (Coupling and Circular Dependencies)
    for mod_name, c_info in module_coupling.items():
        ca = c_info.get("afferent_coupling", 0)
        ce = c_info.get("efferent_coupling", 0)
        total_c = ca + ce
        if total_c > 12:
            smells.append({
                "file_path": mod_name,
                "symbol_name": None,
                "start_line": None,
                "end_line": None,
                "smell_type": "high_coupling",
                "severity": "medium",
                "message": f"Module '{mod_name}' is tightly coupled with {total_c} connected modules (Ca={ca}, Ce={ce}).",
                "evidence": {
                    "afferent_coupling": ca,
                    "efferent_coupling": ce,
                    "instability": c_info.get("instability", 0.0),
                    "depends_on": c_info.get("depends_on", []),
                    "depended_on_by": c_info.get("depended_on_by", []),
                },
            })

    # Circular dependencies
    for c_entry in circular_dependencies:
        cycle_str = c_entry.get("path_display", "")
        smells.append({
            "file_path": c_entry.get("modules", ["root"])[0],
            "symbol_name": None,
            "start_line": None,
            "end_line": None,
            "smell_type": "circular_dependency",
            "severity": c_entry.get("severity", "high"),
            "message": f"Circular module dependency detected: {cycle_str}",
            "evidence": {
                "cycle": c_entry.get("modules", []),
                "cycle_length": c_entry.get("length", 0),
                "path_display": cycle_str,
            },
        })

    return smells
