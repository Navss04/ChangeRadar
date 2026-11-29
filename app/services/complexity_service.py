"""Deterministic code complexity analysis service for Python and multi-language ASTs."""

import ast
import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Python AST Complexity
# ---------------------------------------------------------------------------

class PythonComplexityVisitor(ast.NodeVisitor):
    """AST visitor to compute cyclomatic complexity and max nesting depth for Python functions."""

    def __init__(self):
        self.complexity = 1  # Base complexity
        self.current_depth = 0
        self.max_depth = 0
        self.params_count = 0

    def _enter_branch(self):
        self.complexity += 1
        self.current_depth += 1
        if self.current_depth > self.max_depth:
            self.max_depth = self.current_depth

    def _leave_branch(self):
        self.current_depth = max(0, self.current_depth - 1)

    def visit_If(self, node: ast.If):
        self._enter_branch()
        self.generic_visit(node)
        self._leave_branch()

    def visit_While(self, node: ast.While):
        self._enter_branch()
        self.generic_visit(node)
        self._leave_branch()

    def visit_For(self, node: ast.For):
        self._enter_branch()
        self.generic_visit(node)
        self._leave_branch()

    def visit_AsyncFor(self, node: ast.AsyncFor):
        self._enter_branch()
        self.generic_visit(node)
        self._leave_branch()

    def visit_ExceptHandler(self, node: ast.ExceptHandler):
        self._enter_branch()
        self.generic_visit(node)
        self._leave_branch()

    def visit_With(self, node: ast.With):
        self.current_depth += 1
        if self.current_depth > self.max_depth:
            self.max_depth = self.current_depth
        self.generic_visit(node)
        self.current_depth = max(0, self.current_depth - 1)

    def visit_AsyncWith(self, node: ast.AsyncWith):
        self.visit_With(node)

    def visit_BoolOp(self, node: ast.BoolOp):
        # Each operand beyond the first adds a logical decision path (e.g., A and B adds 1)
        self.complexity += max(0, len(node.values) - 1)
        self.generic_visit(node)

    def visit_comprehension(self, node: ast.comprehension):
        self.complexity += 1
        self.complexity += len(node.ifs)
        self.generic_visit(node)

    def visit_IfExp(self, node: ast.IfExp):  # Ternary
        self.complexity += 1
        self.generic_visit(node)


def compute_python_function_complexity(fn_node: ast.AST) -> Dict[str, Any]:
    """Calculate cyclomatic complexity and nesting depth for a Python FunctionDef or AsyncFunctionDef."""
    visitor = PythonComplexityVisitor()

    # Calculate parameter count
    args = getattr(fn_node, "args", None)
    params_count = 0
    if args:
        params_count = len(args.args) + len(args.kwonlyargs)
        if args.vararg:
            params_count += 1
        if args.kwarg:
            params_count += 1
        # Subtract self/cls for methods
        if args.args and args.args[0].arg in ("self", "cls"):
            params_count = max(0, params_count - 1)

    # Visit body statements
    for stmt in getattr(fn_node, "body", []):
        visitor.visit(stmt)

    return {
        "cyclomatic_complexity": visitor.complexity,
        "max_nesting_depth": visitor.max_depth,
        "parameter_count": params_count,
    }


# ---------------------------------------------------------------------------
# Multi-Language Tree-sitter Complexity
# ---------------------------------------------------------------------------

TS_DECISION_NODE_TYPES = {
    "if_statement", "for_statement", "for_in_statement", "while_statement",
    "do_statement", "switch_case", "catch_clause", "ternary_expression"
}

GO_DECISION_NODE_TYPES = {
    "if_statement", "for_statement", "expression_case_clause",
    "type_case_clause", "communication_case"
}

JAVA_DECISION_NODE_TYPES = {
    "if_statement", "while_statement", "for_statement",
    "enhanced_for_statement", "catch_clause", "switch_label", "ternary_expression"
}


def compute_treesitter_function_complexity(
    ast_node: Any,
    language: str,
) -> Dict[str, Any]:
    """Calculate cyclomatic complexity, nesting depth, and parameters for a Tree-sitter function node."""
    if not ast_node:
        return {"cyclomatic_complexity": 1, "max_nesting_depth": 0, "parameter_count": 0}

    decision_types = TS_DECISION_NODE_TYPES
    if language == "go":
        decision_types = GO_DECISION_NODE_TYPES
    elif language == "java":
        decision_types = JAVA_DECISION_NODE_TYPES

    complexity = 1
    max_depth = 0
    go_err_checks = 0

    def traverse(node: Any, depth: int):
        nonlocal complexity, max_depth, go_err_checks

        is_branch = node.type in decision_types
        if is_branch:
            complexity += 1
            cur_d = depth + 1
            if cur_d > max_depth:
                max_depth = cur_d

            # Language-aware Go error idiom detection (if err != nil)
            if language == "go" and node.type == "if_statement":
                raw_text = node.text.decode("utf-8", errors="replace") if hasattr(node, "text") else ""
                if "err != nil" in raw_text or "err!=nil" in raw_text:
                    go_err_checks += 1
        elif node.type in ("binary_expression", "boolean_expression"):
            op_node = node.child_by_field_name("operator")
            if op_node:
                op_text = op_node.text.decode("utf-8", errors="replace") if hasattr(op_node, "text") else ""
                if op_text in ("&&", "||", "and", "or", "??"):
                    complexity += 1

        next_depth = depth + 1 if is_branch else depth
        for child in node.children:
            traverse(child, next_depth)

    # Find body node to traverse inside
    body = ast_node.child_by_field_name("body") or ast_node
    traverse(body, 0)

    # Parameter count
    param_count = 0
    params_node = ast_node.child_by_field_name("parameters") or ast_node.child_by_field_name("parameter_list")
    if params_node:
        for ch in params_node.children:
            if ch.type in ("parameter_declaration", "required_parameter", "optional_parameter", "formal_parameter"):
                param_count += 1
            elif ch.type == "identifier" and ch.parent == params_node:
                param_count += 1

    return {
        "cyclomatic_complexity": complexity,
        "max_nesting_depth": max_depth,
        "parameter_count": param_count,
        "go_error_checks": go_err_checks,
    }


# ---------------------------------------------------------------------------
# General Complexity Analyzer for CodeSymbol
# ---------------------------------------------------------------------------

def analyze_symbol_complexity(
    symbol: Any,
    source_code: Optional[str] = None,
    language: str = "python",
) -> Dict[str, Any]:
    """Compute complexity metrics for any parsed CodeSymbol or ParsedSymbol."""
    s_type = getattr(symbol, "symbol_type", "")
    s_line = getattr(symbol, "start_line", 1)
    e_line = getattr(symbol, "end_line", s_line)
    lines_count = max(1, e_line - s_line + 1)

    if s_type not in ("function", "method"):
        return {
            "lines_count": lines_count,
            "cyclomatic_complexity": 1,
            "max_nesting_depth": 0,
            "parameter_count": 0,
        }

    ast_node = getattr(symbol, "ast_node", None)
    src = source_code or getattr(symbol, "source_code", None)

    if language == "python":
        if ast_node and isinstance(ast_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            res = compute_python_function_complexity(ast_node)
        elif src:
            try:
                mod = ast.parse(src)
                if mod.body and isinstance(mod.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
                    res = compute_python_function_complexity(mod.body[0])
                else:
                    res = {"cyclomatic_complexity": 1, "max_nesting_depth": 0, "parameter_count": 0}
            except Exception:
                res = {"cyclomatic_complexity": 1, "max_nesting_depth": 0, "parameter_count": 0}
        else:
            res = {"cyclomatic_complexity": 1, "max_nesting_depth": 0, "parameter_count": 0}
    else:
        # Tree-sitter based
        res = compute_treesitter_function_complexity(ast_node, language)

    res["lines_count"] = lines_count
    return res
