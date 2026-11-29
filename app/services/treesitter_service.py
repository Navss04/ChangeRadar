"""Tree-sitter multi-language code intelligence and AST parsing service.

Supports TypeScript, JavaScript, TSX, Go, Java, Rust, C, and C++.
Preserves the existing Python standard library AST implementation in parser_service.py.
Extracts functions, methods, classes, interfaces, structs, imports, and caller-callee relationships.
"""

import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple

import tree_sitter_languages

from app.services.parser_service import ParsedSymbol

logger = logging.getLogger(__name__)

# Extension to Tree-sitter language identifier mapping
LANGUAGE_BY_EXT: Dict[str, str] = {
    # JavaScript & TypeScript
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
    # Go
    ".go": "go",
    # Java
    ".java": "java",
    # Rust
    ".rs": "rust",
    # C & C++
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".hxx": "cpp",
    # Python (supported for treesitter dispatch, though parser_service handles standard AST)
    ".py": "python",
}

# Source code extensions supported for full code-level AST intelligence
SUPPORTED_SOURCE_EXTENSIONS: Set[str] = set(LANGUAGE_BY_EXT.keys())

# Cache loaded parser instances to avoid re-initialization overhead
_PARSER_CACHE: Dict[str, Any] = {}


def detect_language(file_path: str) -> Optional[str]:
    """Detect programming language from file extension."""
    if not file_path:
        return None
    norm = file_path.lower().replace("\\", "/")
    # Check compound extensions if any
    for ext, lang in LANGUAGE_BY_EXT.items():
        if norm.endswith(ext):
            return lang
    return None


def is_supported_language(file_path: str) -> bool:
    """Check if file extension corresponds to a supported code-intelligence language."""
    return detect_language(file_path) is not None


def get_parser(language: str) -> Any:
    """Get or load a cached Tree-sitter parser for the given language."""
    if language not in _PARSER_CACHE:
        try:
            parser = tree_sitter_languages.get_parser(language)
            _PARSER_CACHE[language] = parser
        except Exception as exc:
            logger.error("Failed to load Tree-sitter parser for language '%s': %s", language, exc)
            raise ValueError(f"Tree-sitter grammar for '{language}' unavailable: {exc}") from exc
    return _PARSER_CACHE[language]


# ---------------------------------------------------------------------------
# AST Extraction Logic per Language Family
# ---------------------------------------------------------------------------

def _extract_source_segment(source_bytes: bytes, start_byte: int, end_byte: int) -> str:
    """Decode a segment of source code safely."""
    try:
        return source_bytes[start_byte:end_byte].decode("utf-8", errors="replace")
    except Exception:
        return ""


def _extract_js_ts_symbols(
    root_node: Any,
    source_bytes: bytes,
    source_lines: List[str],
) -> List[ParsedSymbol]:
    """Extract functions, classes, interfaces, methods, and imports from JS/TS/TSX AST."""
    symbols: List[ParsedSymbol] = []

    def visit(node: Any, parent_class: Optional[str] = None):
        node_type = node.type

        # 1. Function declaration: function foo(...) { ... }
        if node_type == "function_declaration":
            name_node = node.child_by_field_name("name")
            if name_node:
                name = name_node.text.decode("utf-8", errors="replace")
                s_line = node.start_point[0] + 1
                e_line = node.end_point[0] + 1
                body_node = node.child_by_field_name("body")
                b_start = body_node.start_point[0] + 1 if body_node else s_line
                src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte)
                symbols.append(
                    ParsedSymbol(
                        name=name,
                        symbol_type="function",
                        start_line=s_line,
                        end_line=e_line,
                        signature=f"function {name}(...)",
                        docstring=None,
                        source_code=src,
                        parent_class=parent_class,
                        body_start_line=b_start,
                        ast_node=node,
                    )
                )

        # 2. Variable declaration with arrow function or function expression:
        # const add = (a, b) => a + b; or let calc = function() {}
        elif node_type in ("lexical_declaration", "variable_declaration"):
            for child in node.children:
                if child.type == "variable_declarator":
                    name_node = child.child_by_field_name("name")
                    val_node = child.child_by_field_name("value")
                    if name_node and val_node and val_node.type in ("arrow_function", "function_expression"):
                        name = name_node.text.decode("utf-8", errors="replace")
                        s_line = child.start_point[0] + 1
                        e_line = child.end_point[0] + 1
                        body_node = val_node.child_by_field_name("body")
                        b_start = body_node.start_point[0] + 1 if body_node else s_line
                        src = _extract_source_segment(source_bytes, child.start_byte, child.end_byte)
                        symbols.append(
                            ParsedSymbol(
                                name=name,
                                symbol_type="function",
                                start_line=s_line,
                                end_line=e_line,
                                signature=f"const {name} = (...) => ...",
                                docstring=None,
                                source_code=src,
                                parent_class=parent_class,
                                body_start_line=b_start,
                                ast_node=child,
                            )
                        )

        # 3. Class declaration: class Foo extends Bar implements Baz { ... }
        elif node_type == "class_declaration":
            name_node = node.child_by_field_name("name")
            if name_node:
                class_name = name_node.text.decode("utf-8", errors="replace")
                s_line = node.start_point[0] + 1
                e_line = node.end_point[0] + 1
                body_node = node.child_by_field_name("body")
                src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte)

                # Extract heritage (extends, implements)
                heritage_data: Dict[str, Any] = {"extends": None, "implements": []}
                for ch in node.children:
                    if ch.type == "class_heritage":
                        for sub in ch.children:
                            if sub.type == "extends_clause":
                                for term in sub.children:
                                    if term.type in ("identifier", "type_identifier", "nested_type_identifier"):
                                        heritage_data["extends"] = term.text.decode("utf-8", errors="replace")
                                        break
                            elif sub.type == "implements_clause":
                                for term in sub.children:
                                    if term.type in ("identifier", "type_identifier", "nested_type_identifier"):
                                        heritage_data["implements"].append(term.text.decode("utf-8", errors="replace"))

                symbols.append(
                    ParsedSymbol(
                        name=class_name,
                        symbol_type="class",
                        start_line=s_line,
                        end_line=e_line,
                        signature=f"class {class_name}",
                        docstring=None,
                        source_code=src,
                        parent_class=None,
                        ast_node=node,
                        heritage=heritage_data if (heritage_data["extends"] or heritage_data["implements"]) else None,
                    )
                )
                if body_node:
                    for member in body_node.children:
                        if member.type == "method_definition":
                            m_name_node = member.child_by_field_name("name")
                            if m_name_node:
                                m_name = m_name_node.text.decode("utf-8", errors="replace")
                                m_s_line = member.start_point[0] + 1
                                m_e_line = member.end_point[0] + 1
                                m_body = member.child_by_field_name("body")
                                m_b_start = m_body.start_point[0] + 1 if m_body else m_s_line
                                m_src = _extract_source_segment(source_bytes, member.start_byte, member.end_byte)
                                symbols.append(
                                    ParsedSymbol(
                                        name=m_name,
                                        symbol_type="method",
                                        start_line=m_s_line,
                                        end_line=m_e_line,
                                        signature=f"{m_name}(...)",
                                        docstring=None,
                                        source_code=m_src,
                                        parent_class=class_name,
                                        body_start_line=m_b_start,
                                        ast_node=member,
                                    )
                                )

        # 4. Interface / Type Alias (TypeScript): interface Config extends Base { ... } / type Action = ...
        elif node_type in ("interface_declaration", "type_alias_declaration"):
            name_node = node.child_by_field_name("name")
            if name_node:
                name = name_node.text.decode("utf-8", errors="replace")
                s_line = node.start_point[0] + 1
                e_line = node.end_point[0] + 1
                src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte)
                kw = "interface" if node_type == "interface_declaration" else "type"

                iface_heritage: Dict[str, Any] = {"extends": None, "implements": []}
                for ch in node.children:
                    if ch.type == "extends_type_clause":
                        for term in ch.children:
                            if term.type in ("identifier", "type_identifier", "nested_type_identifier"):
                                iface_heritage["implements"].append(term.text.decode("utf-8", errors="replace"))

                symbols.append(
                    ParsedSymbol(
                        name=name,
                        symbol_type="class",  # mapped cleanly to class for DB compatibility
                        start_line=s_line,
                        end_line=e_line,
                        signature=f"{kw} {name}",
                        docstring=None,
                        source_code=src,
                        parent_class=None,
                        ast_node=node,
                        heritage=iface_heritage if iface_heritage["implements"] else None,
                    )
                )

        # 5. Imports: import { a, b } from './module'; or import foo from 'bar';
        elif node_type == "import_statement":
            src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte).strip()
            # Find imported specifiers or default import
            spec_names = []
            for child in node.children:
                if child.type == "import_clause":
                    for sub in child.children:
                        if sub.type == "identifier":
                            spec_names.append(sub.text.decode("utf-8", errors="replace"))
                        elif sub.type == "named_imports":
                            for imp_spec in sub.children:
                                if imp_spec.type == "import_specifier":
                                    n = imp_spec.child_by_field_name("name")
                                    if n:
                                        spec_names.append(n.text.decode("utf-8", errors="replace"))
            import_label = ", ".join(spec_names) if spec_names else src
            symbols.append(
                ParsedSymbol(
                    name=import_label,
                    symbol_type="import",
                    start_line=node.start_point[0] + 1,
                    end_line=node.end_point[0] + 1,
                    signature=src,
                    docstring=None,
                    source_code=src,
                    ast_node=node,
                )
            )

        # Recurse through export_statement and top-level constructs
        if node_type == "export_statement":
            for child in node.children:
                if child.type != "export":
                    visit(child, parent_class=parent_class)
        elif node_type == "program":
            for child in node.children:
                visit(child, parent_class=parent_class)

    visit(root_node)
    return symbols


def _extract_go_symbols(
    root_node: Any,
    source_bytes: bytes,
    source_lines: List[str],
) -> List[ParsedSymbol]:
    """Extract functions, methods, struct types, and imports from Go AST."""
    symbols: List[ParsedSymbol] = []

    for node in root_node.children:
        node_type = node.type

        # 1. Functions: func Process(x int) int { ... }
        if node_type == "function_declaration":
            name_node = node.child_by_field_name("name")
            if name_node:
                name = name_node.text.decode("utf-8", errors="replace")
                s_line = node.start_point[0] + 1
                e_line = node.end_point[0] + 1
                body_node = node.child_by_field_name("body")
                b_start = body_node.start_point[0] + 1 if body_node else s_line
                src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte)
                symbols.append(
                    ParsedSymbol(
                        name=name,
                        symbol_type="function",
                        start_line=s_line,
                        end_line=e_line,
                        signature=f"func {name}(...)",
                        docstring=None,
                        source_code=src,
                        parent_class=None,
                        body_start_line=b_start,
                        ast_node=node,
                    )
                )

        # 2. Methods: func (s *Server) Start() error { ... }
        elif node_type == "method_declaration":
            name_node = node.child_by_field_name("name")
            recv_node = node.child_by_field_name("receiver")
            if name_node:
                name = name_node.text.decode("utf-8", errors="replace")
                parent = None
                if recv_node:
                    recv_text = recv_node.text.decode("utf-8", errors="replace")
                    # Extract type from (s *Server) or (Server)
                    parts = recv_text.strip("() ").split()
                    parent = parts[-1].strip("*& ") if parts else None
                s_line = node.start_point[0] + 1
                e_line = node.end_point[0] + 1
                body_node = node.child_by_field_name("body")
                b_start = body_node.start_point[0] + 1 if body_node else s_line
                src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte)
                symbols.append(
                    ParsedSymbol(
                        name=name,
                        symbol_type="method",
                        start_line=s_line,
                        end_line=e_line,
                        signature=f"func ({parent}) {name}(...)",
                        docstring=None,
                        source_code=src,
                        parent_class=parent,
                        body_start_line=b_start,
                        ast_node=node,
                    )
                )

        # 3. Types (Structs / Interfaces): type Server struct { ... }
        elif node_type == "type_declaration":
            for child in node.children:
                if child.type == "type_spec":
                    name_node = child.child_by_field_name("name")
                    if name_node:
                        name = name_node.text.decode("utf-8", errors="replace")
                        s_line = node.start_point[0] + 1
                        e_line = node.end_point[0] + 1
                        src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte)
                        symbols.append(
                            ParsedSymbol(
                                name=name,
                                symbol_type="class",
                                start_line=s_line,
                                end_line=e_line,
                                signature=f"type {name}",
                                docstring=None,
                                source_code=src,
                                parent_class=None,
                                ast_node=node,
                            )
                        )

        # 4. Imports: import "fmt" or import ( ... )
        elif node_type == "import_declaration":
            src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte).strip()
            symbols.append(
                ParsedSymbol(
                    name=src,
                    symbol_type="import",
                    start_line=node.start_point[0] + 1,
                    end_line=node.end_point[0] + 1,
                    signature=src,
                    docstring=None,
                    source_code=src,
                    ast_node=node,
                )
            )

    return symbols


def _extract_java_symbols(
    root_node: Any,
    source_bytes: bytes,
    source_lines: List[str],
) -> List[ParsedSymbol]:
    """Extract classes, interfaces, methods, and imports from Java AST."""
    symbols: List[ParsedSymbol] = []

    def visit(node: Any, parent_class: Optional[str] = None):
        node_type = node.type

        # 1. Class / Interface / Enum: public class App { ... }
        if node_type in ("class_declaration", "interface_declaration", "enum_declaration"):
            name_node = node.child_by_field_name("name")
            if name_node:
                class_name = name_node.text.decode("utf-8", errors="replace")
                s_line = node.start_point[0] + 1
                e_line = node.end_point[0] + 1
                body_node = node.child_by_field_name("body")
                src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte)

                # Extract Java heritage (superclass / interfaces)
                java_heritage: dict[str, Any] = {"extends": None, "implements": []}
                sclass_node = node.child_by_field_name("superclass")
                if sclass_node:
                    for sc_c in sclass_node.children:
                        if sc_c.type in ("type_identifier", "scoped_type_identifier"):
                            java_heritage["extends"] = sc_c.text.decode("utf-8", errors="replace")
                ifaces_node = node.child_by_field_name("interfaces")
                if ifaces_node:
                    for if_c in ifaces_node.children:
                        if if_c.type in ("type_identifier", "scoped_type_identifier"):
                            java_heritage["implements"].append(if_c.text.decode("utf-8", errors="replace"))
                        elif if_c.type == "type_list":
                            for tl_c in if_c.children:
                                if tl_c.type in ("type_identifier", "scoped_type_identifier"):
                                    java_heritage["implements"].append(tl_c.text.decode("utf-8", errors="replace"))
                has_heritage = bool(java_heritage["extends"] or java_heritage["implements"])

                symbols.append(
                    ParsedSymbol(
                        name=class_name,
                        symbol_type="class",
                        start_line=s_line,
                        end_line=e_line,
                        signature=f"class {class_name}",
                        docstring=None,
                        source_code=src,
                        parent_class=parent_class,
                        ast_node=node,
                        heritage=java_heritage if has_heritage else None,
                    )
                )
                if body_node:
                    for member in body_node.children:
                        if member.type in ("method_declaration", "constructor_declaration"):
                            m_name_node = member.child_by_field_name("name")
                            if m_name_node:
                                m_name = m_name_node.text.decode("utf-8", errors="replace")
                                m_s_line = member.start_point[0] + 1
                                m_e_line = member.end_point[0] + 1
                                m_body = member.child_by_field_name("body")
                                m_b_start = m_body.start_point[0] + 1 if m_body else m_s_line
                                m_src = _extract_source_segment(source_bytes, member.start_byte, member.end_byte)
                                symbols.append(
                                    ParsedSymbol(
                                        name=m_name,
                                        symbol_type="method",
                                        start_line=m_s_line,
                                        end_line=m_e_line,
                                        signature=f"{m_name}(...)",
                                        docstring=None,
                                        source_code=m_src,
                                        parent_class=class_name,
                                        body_start_line=m_b_start,
                                        ast_node=member,
                                    )
                                )
                        elif member.type in ("class_declaration", "interface_declaration"):
                            visit(member, parent_class=class_name)

        # 2. Imports: import java.util.List;
        elif node_type == "import_declaration":
            src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte).strip()
            symbols.append(
                ParsedSymbol(
                    name=src,
                    symbol_type="import",
                    start_line=node.start_point[0] + 1,
                    end_line=node.end_point[0] + 1,
                    signature=src,
                    docstring=None,
                    source_code=src,
                    ast_node=node,
                )
            )

        elif node_type == "program":
            for child in node.children:
                visit(child, parent_class=parent_class)

    visit(root_node)
    return symbols


def _extract_rust_symbols(
    root_node: Any,
    source_bytes: bytes,
    source_lines: List[str],
) -> List[ParsedSymbol]:
    """Extract functions, structs, enums, traits, impl methods, and use items from Rust AST."""
    symbols: List[ParsedSymbol] = []

    def visit(node: Any, current_impl: Optional[str] = None):
        node_type = node.type

        # 1. Functions: fn process() { ... }
        if node_type == "function_item":
            name_node = node.child_by_field_name("name")
            if name_node:
                name = name_node.text.decode("utf-8", errors="replace")
                s_line = node.start_point[0] + 1
                e_line = node.end_point[0] + 1
                body_node = node.child_by_field_name("body")
                b_start = body_node.start_point[0] + 1 if body_node else s_line
                src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte)
                sym_type = "method" if current_impl else "function"
                symbols.append(
                    ParsedSymbol(
                        name=name,
                        symbol_type=sym_type,
                        start_line=s_line,
                        end_line=e_line,
                        signature=f"fn {name}(...)",
                        docstring=None,
                        source_code=src,
                        parent_class=current_impl,
                        body_start_line=b_start,
                        ast_node=node,
                    )
                )

        # 2. Structs, Enums, Traits: struct Config { ... } / trait Handler { ... }
        elif node_type in ("struct_item", "enum_item", "trait_item"):
            name_node = node.child_by_field_name("name")
            if name_node:
                name = name_node.text.decode("utf-8", errors="replace")
                s_line = node.start_point[0] + 1
                e_line = node.end_point[0] + 1
                src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte)
                symbols.append(
                    ParsedSymbol(
                        name=name,
                        symbol_type="class",
                        start_line=s_line,
                        end_line=e_line,
                        signature=f"{node_type.split('_')[0]} {name}",
                        docstring=None,
                        source_code=src,
                        parent_class=None,
                        ast_node=node,
                    )
                )

        # 3. Impl blocks: impl Config { fn new() { ... } }
        elif node_type == "impl_item":
            type_node = node.child_by_field_name("type")
            impl_name = type_node.text.decode("utf-8", errors="replace") if type_node else None
            body_node = node.child_by_field_name("body")
            if body_node:
                for member in body_node.children:
                    visit(member, current_impl=impl_name)

        # 4. Use declarations: use std::collections::HashMap;
        elif node_type == "use_declaration":
            src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte).strip()
            symbols.append(
                ParsedSymbol(
                    name=src,
                    symbol_type="import",
                    start_line=node.start_point[0] + 1,
                    end_line=node.end_point[0] + 1,
                    signature=src,
                    docstring=None,
                    source_code=src,
                    ast_node=node,
                )
            )

        elif node_type == "source_file":
            for child in node.children:
                visit(child, current_impl=current_impl)

    visit(root_node)
    return symbols


def _extract_c_cpp_symbols(
    root_node: Any,
    source_bytes: bytes,
    source_lines: List[str],
) -> List[ParsedSymbol]:
    """Extract functions, classes, structs, and includes from C and C++ AST."""
    symbols: List[ParsedSymbol] = []

    def visit(node: Any, parent_class: Optional[str] = None):
        node_type = node.type

        # 1. Functions & Methods: void Engine::start() {} or int main() {}
        if node_type == "function_definition":
            decl_node = node.child_by_field_name("declarator")
            # In C/C++, declarator can be function_declarator or pointer_declarator
            while decl_node and decl_node.type in ("pointer_declarator", "reference_declarator"):
                decl_node = decl_node.child_by_field_name("declarator")

            name = None
            parent = parent_class
            if decl_node:
                if decl_node.type == "function_declarator":
                    inner_decl = decl_node.child_by_field_name("declarator")
                    if inner_decl:
                        if inner_decl.type in ("scoped_identifier", "qualified_identifier"):
                            scope_node = inner_decl.child_by_field_name("scope")
                            id_node = inner_decl.child_by_field_name("name")
                            if id_node:
                                name = id_node.text.decode("utf-8", errors="replace")
                            if scope_node:
                                parent = scope_node.text.decode("utf-8", errors="replace")
                            if not name:
                                raw_text = inner_decl.text.decode("utf-8", errors="replace")
                                if "::" in raw_text:
                                    parts = raw_text.split("::")
                                    parent = parts[0]
                                    name = parts[-1]
                        else:
                            name = inner_decl.text.decode("utf-8", errors="replace")
                    else:
                        name = decl_node.text.decode("utf-8", errors="replace")
                else:
                    name = decl_node.text.decode("utf-8", errors="replace")

            if name:
                s_line = node.start_point[0] + 1
                e_line = node.end_point[0] + 1
                body_node = node.child_by_field_name("body")
                b_start = body_node.start_point[0] + 1 if body_node else s_line
                src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte)
                symbols.append(
                    ParsedSymbol(
                        name=name,
                        symbol_type="method" if parent else "function",
                        start_line=s_line,
                        end_line=e_line,
                        signature=f"{name}(...)",
                        docstring=None,
                        source_code=src,
                        parent_class=parent,
                        body_start_line=b_start,
                        ast_node=node,
                    )
                )

        # 2. Classes & Structs: class Engine { ... }; or struct Node { ... };
        elif node_type in ("class_specifier", "struct_specifier"):
            name_node = node.child_by_field_name("name")
            if name_node:
                class_name = name_node.text.decode("utf-8", errors="replace")
                s_line = node.start_point[0] + 1
                e_line = node.end_point[0] + 1
                src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte)
                symbols.append(
                    ParsedSymbol(
                        name=class_name,
                        symbol_type="class",
                        start_line=s_line,
                        end_line=e_line,
                        signature=f"{node_type.split('_')[0]} {class_name}",
                        docstring=None,
                        source_code=src,
                        parent_class=None,
                        ast_node=node,
                    )
                )
                body_node = node.child_by_field_name("body")
                if body_node:
                    for member in body_node.children:
                        if member.type == "function_definition":
                            visit(member, parent_class=class_name)

        # 3. Includes: #include <vector> or #include "header.h"
        elif node_type == "preproc_include":
            src = _extract_source_segment(source_bytes, node.start_byte, node.end_byte).strip()
            symbols.append(
                ParsedSymbol(
                    name=src,
                    symbol_type="import",
                    start_line=node.start_point[0] + 1,
                    end_line=node.end_point[0] + 1,
                    signature=src,
                    docstring=None,
                    source_code=src,
                    ast_node=node,
                )
            )

        elif node_type == "translation_unit":
            for child in node.children:
                visit(child, parent_class=parent_class)

    visit(root_node)
    return symbols


# ---------------------------------------------------------------------------
# Public Unified Parser API
# ---------------------------------------------------------------------------

def parse_source_code(source: str, file_path: str, language: Optional[str] = None) -> List[ParsedSymbol]:
    """Parse source code for any supported programming language into ParsedSymbol instances.

    If language is 'python', returns Python AST symbols from parser_service.
    For TypeScript, JavaScript, Go, Java, Rust, C, and C++, uses Tree-sitter.
    """
    lang = language or detect_language(file_path)
    if not lang:
        return []

    # Preserve 100% existing Python standard library AST implementation
    if lang == "python":
        from app.services.parser_service import parse_python_source
        return parse_python_source(source, filename=file_path)

    try:
        parser = get_parser(lang)
    except Exception as exc:
        logger.warning("Could not load parser for %s (%s): %s", file_path, lang, exc)
        return []

    source_bytes = source.encode("utf-8")
    try:
        tree = parser.parse(source_bytes)
    except Exception as exc:
        logger.warning("Tree-sitter parse error in %s (%s): %s", file_path, lang, exc)
        return []

    source_lines = source.splitlines(keepends=True)
    root = tree.root_node

    if lang in ("javascript", "typescript", "tsx"):
        return _extract_js_ts_symbols(root, source_bytes, source_lines)
    elif lang == "go":
        return _extract_go_symbols(root, source_bytes, source_lines)
    elif lang == "java":
        return _extract_java_symbols(root, source_bytes, source_lines)
    elif lang == "rust":
        return _extract_rust_symbols(root, source_bytes, source_lines)
    elif lang in ("c", "cpp"):
        return _extract_c_cpp_symbols(root, source_bytes, source_lines)

    return []


# Alias for backwards and test compatibility
parse_source_string = parse_source_code


def parse_source_file(file_path: str, language: Optional[str] = None) -> List[ParsedSymbol]:
    """Read and parse a source file using the appropriate language parser."""
    lang = language or detect_language(file_path)
    if not lang:
        return []

    if lang == "python":
        from app.services.parser_service import parse_python_file
        return parse_python_file(file_path)

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as fh:
            content = fh.read()
    except Exception as exc:
        logger.warning("Failed to read file %s: %s", file_path, exc)
        return []

    return parse_source_code(content, file_path=file_path, language=lang)


# ---------------------------------------------------------------------------
# Call Graph and Import Extraction
# ---------------------------------------------------------------------------

def extract_imports_and_calls(source: str, file_path: str, language: Optional[str] = None) -> Dict[str, Any]:
    """Extract caller-callee call references and imports from source code."""
    lang = language or detect_language(file_path)
    if not lang:
        return {"calls_by_symbol": {}, "imports": {}}

    if lang == "python":
        from app.services.parser_service import extract_imports_and_calls as py_extract
        return py_extract(source, filename=file_path)

    symbols = parse_source_code(source, file_path=file_path, language=lang)
    calls_by_sym: Dict[str, List[Dict[str, Any]]] = {}
    imports: Dict[str, Any] = {}
    reexports: List[Dict[str, Any]] = []
    heritage_map: Dict[str, Dict[str, Any]] = {}
    package_name: Optional[str] = None

    for s in symbols:
        if s.symbol_type == "import":
            imports[s.name] = {"source": s.source_code, "line": s.start_line}
        elif s.symbol_type == "class" and getattr(s, "heritage", None):
            heritage_map[s.name] = s.heritage

    # Helper: map call expressions to containing functions/methods
    try:
        parser = get_parser(lang)
        source_bytes = source.encode("utf-8")
        tree = parser.parse(source_bytes)
    except Exception:
        return {"calls_by_symbol": calls_by_sym, "imports": imports, "reexports": reexports, "heritage": heritage_map}

    # Scan structured imports and re-exports from AST
    def scan_imports(node: Any):
        if node.type == "import_statement":
            source_node = node.child_by_field_name("source")
            mod_str = source_node.text.decode("utf-8", errors="replace").strip("'\"`") if source_node else ""
            for child in node.children:
                if child.type == "import_clause":
                    for sub in child.children:
                        if sub.type == "identifier":
                            imp_name = sub.text.decode("utf-8", errors="replace")
                            imports[imp_name] = {"module": mod_str, "name": imp_name}
                        elif sub.type == "named_imports":
                            for imp_spec in sub.children:
                                if imp_spec.type == "import_specifier":
                                    n = imp_spec.child_by_field_name("name")
                                    alias = imp_spec.child_by_field_name("alias")
                                    if n:
                                        n_text = n.text.decode("utf-8", errors="replace")
                                        alias_text = alias.text.decode("utf-8", errors="replace") if alias else n_text
                                        imports[alias_text] = {"module": mod_str, "name": n_text}
        elif node.type == "export_statement":
            source_node = node.child_by_field_name("source")
            mod_str = source_node.text.decode("utf-8", errors="replace").strip("'\"`") if source_node else ""
            if mod_str:
                for child in node.children:
                    if child.type == "*":
                        reexports.append({
                            "type": "all",
                            "source": mod_str,
                            "line": node.start_point[0] + 1,
                        })
                    elif child.type == "namespace_export":
                        ns_name = ""
                        for sub in child.children:
                            if sub.type == "identifier":
                                ns_name = sub.text.decode("utf-8", errors="replace")
                        reexports.append({
                            "type": "namespace",
                            "source": mod_str,
                            "namespace": ns_name,
                            "line": node.start_point[0] + 1,
                        })
                    elif child.type == "export_clause":
                        for imp_spec in child.children:
                            if imp_spec.type == "export_specifier":
                                n = imp_spec.child_by_field_name("name")
                                alias = imp_spec.child_by_field_name("alias")
                                if n:
                                    n_text = n.text.decode("utf-8", errors="replace")
                                    alias_text = alias.text.decode("utf-8", errors="replace") if alias else n_text
                                    reexports.append({
                                        "type": "named",
                                        "source": mod_str,
                                        "name": n_text,
                                        "export_name": alias_text,
                                        "line": node.start_point[0] + 1,
                                    })
        elif node.type == "package_clause":
            for child in node.children:
                if child.type in ("package_identifier", "identifier"):
                    package_name = child.text.decode("utf-8", errors="replace")
        elif node.type == "package_declaration":
            raw = node.text.decode("utf-8", errors="replace").replace("package", "").replace(";", "").strip()
            if raw:
                package_name = raw
        elif node.type == "import_declaration":
            raw_text = node.text.decode("utf-8", errors="replace").replace("import", "").replace("static", "").replace(";", "").strip()
            if raw_text.endswith(".*"):
                wildcard_pkg = raw_text[:-2]
                imports.setdefault("*", []).append({"module": wildcard_pkg, "wildcard": True})
            else:
                parts = raw_text.split(".")
                if parts:
                    leaf_name = parts[-1]
                    mod_pkg = ".".join(parts[:-1])
                    imports[leaf_name] = {"module": mod_pkg, "name": leaf_name}
        elif node.type == "import_spec":
            path_node = node.child_by_field_name("path")
            name_node = node.child_by_field_name("name")
            if path_node:
                p_text = path_node.text.decode("utf-8", errors="replace").strip('"')
                leaf = name_node.text.decode("utf-8", errors="replace") if name_node else p_text.split("/")[-1]
                imports[leaf] = {"module": p_text, "name": leaf}

        for c in node.children:
            scan_imports(c)

    scan_imports(tree.root_node)

    # Find all call expressions in AST
    call_records: List[Tuple[str, int, int]] = []  # (called_name, start_line, end_line)

    def scan_calls(node: Any):
        if node.type in ("call_expression", "method_invocation", "method_call_expression"):
            fn_node = node.child_by_field_name("function")
            if fn_node:
                call_text = fn_node.text.decode("utf-8", errors="replace")
                call_records.append((call_text, node.start_point[0] + 1, node.end_point[0] + 1))
            else:
                obj_node = node.child_by_field_name("object")
                name_node = node.child_by_field_name("name")
                if obj_node and name_node:
                    obj_t = obj_node.text.decode("utf-8", errors="replace")
                    name_t = name_node.text.decode("utf-8", errors="replace")
                    call_records.append((f"{obj_t}.{name_t}", node.start_point[0] + 1, node.end_point[0] + 1))
                elif name_node:
                    name_t = name_node.text.decode("utf-8", errors="replace")
                    call_records.append((name_t, node.start_point[0] + 1, node.end_point[0] + 1))
        for c in node.children:
            scan_calls(c)

    scan_calls(tree.root_node)

    # Associate calls with the enclosing function/method symbol
    func_symbols = [s for s in symbols if s.symbol_type in ("function", "method")]
    for called_text, c_start, c_end in call_records:
        for f in func_symbols:
            if f.start_line <= c_start <= f.end_line:
                sym_key = f"{f.parent_class}.{f.name}" if f.parent_class else f.name
                clean_target = called_text.split("(")[0].strip()
                if clean_target:
                    calls_by_sym.setdefault(sym_key, []).append({
                        "target": clean_target,
                        "line": c_start,
                    })
                break

    return {
        "calls_by_symbol": calls_by_sym,
        "imports": imports,
        "reexports": reexports,
        "heritage": heritage_map,
        "package_name": package_name,
    }


# ---------------------------------------------------------------------------
# Multi-Language Symbol Diffing
# ---------------------------------------------------------------------------

def diff_symbols(
    base_source: Optional[str],
    head_source: Optional[str],
    file_path: str,
    line_ranges: List[Tuple[int, int]],
    old_line_ranges: Optional[List[Tuple[int, int]]] = None,
    language: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Determine modified, added, and deleted code symbols between two file versions."""
    lang = language or detect_language(file_path)
    if not lang:
        return []

    # Preserve Python diffing implementation
    if lang == "python":
        from app.services.parser_service import diff_python_symbols
        return diff_python_symbols(
            base_source=base_source,
            head_source=head_source,
            file_path=file_path,
            line_ranges=line_ranges,
            old_line_ranges=old_line_ranges,
        )

    base_symbols = parse_source_code(base_source, file_path=file_path, language=lang) if base_source else []
    head_symbols = parse_source_code(head_source, file_path=file_path, language=lang) if head_source else []

    base_by_name = {s.name: s for s in base_symbols}
    head_by_name = {s.name: s for s in head_symbols}

    result: List[Dict[str, Any]] = []

    def line_in_ranges(line_start: int, line_end: int, ranges: List[Tuple[int, int]]) -> bool:
        for r_start, r_end in ranges:
            if max(line_start, r_start) <= min(line_end, r_end):
                return True
        return False

    # Check for Modified and Added symbols in HEAD
    for s in head_symbols:
        if s.symbol_type == "import":
            continue
        is_changed = line_in_ranges(s.start_line, s.end_line, line_ranges)
        if s.name not in base_by_name:
            if is_changed or not base_source:
                result.append({
                    "id": f"{file_path}:{s.name}",
                    "name": s.name,
                    "qualified_name": f"{s.parent_class}.{s.name}" if s.parent_class else s.name,
                    "file_path": file_path,
                    "symbol_type": s.symbol_type,
                    "change_type": "added",
                    "start_line": s.start_line,
                    "end_line": s.end_line,
                    "signature": s.signature,
                    "language": lang,
                })
        else:
            base_sym = base_by_name[s.name]
            sig_changed = (s.signature != base_sym.signature)
            body_changed = (s.source_code.strip() != base_sym.source_code.strip())
            if is_changed or sig_changed or body_changed:
                result.append({
                    "id": f"{file_path}:{s.name}",
                    "name": s.name,
                    "qualified_name": f"{s.parent_class}.{s.name}" if s.parent_class else s.name,
                    "file_path": file_path,
                    "symbol_type": s.symbol_type,
                    "change_type": "modified",
                    "start_line": s.start_line,
                    "end_line": s.end_line,
                    "signature": s.signature,
                    "signature_changed": sig_changed,
                    "language": lang,
                })

    # Check for Deleted symbols
    if old_line_ranges:
        for b_sym in base_symbols:
            if b_sym.symbol_type == "import":
                continue
            if b_sym.name not in head_by_name:
                if line_in_ranges(b_sym.start_line, b_sym.end_line, old_line_ranges):
                    result.append({
                        "id": f"{file_path}:{b_sym.name}",
                        "name": b_sym.name,
                        "qualified_name": f"{b_sym.parent_class}.{b_sym.name}" if b_sym.parent_class else b_sym.name,
                        "file_path": file_path,
                        "symbol_type": b_sym.symbol_type,
                        "change_type": "deleted",
                        "start_line": b_sym.start_line,
                        "end_line": b_sym.end_line,
                        "signature": b_sym.signature,
                        "language": lang,
                    })

    return result
