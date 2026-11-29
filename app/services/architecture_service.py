"""Architecture service: deterministic repository structure analysis and module dependency graph."""

import logging
import os
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set, Tuple

import networkx as nx

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 1. Repository Structure Analysis
# ---------------------------------------------------------------------------

KNOWN_ENTRY_POINT_FILENAMES = {
    # Python
    "main.py", "app.py", "wsgi.py", "asgi.py", "manage.py", "__main__.py", "server.py", "run.py",
    # TypeScript / JavaScript
    "index.ts", "index.js", "main.ts", "main.tsx", "server.ts", "app.tsx", "page.tsx", "layout.tsx",
    # Go
    "main.go",
    # Java
    "Application.java", "Main.java", "App.java"
}

KNOWN_MANIFEST_FILENAMES = {
    "package.json", "tsconfig.json", "jsconfig.json", "pom.xml", "build.gradle",
    "go.mod", "go.sum", "requirements.txt", "pyproject.toml", "setup.py",
    "Cargo.toml", "Dockerfile", "docker-compose.yml", "Makefile"
}


def _get_module_name(file_path: str, language: Optional[str] = None) -> str:
    """Determine a normalized module/package name from a file path."""
    clean = file_path.replace("\\", "/").lstrip("/")
    parts = clean.split("/")
    if len(parts) == 1:
        return "root"
    # For standard project layouts like src/components/button.tsx -> src/components
    # or app/services/user_service.py -> app/services
    dir_parts = parts[:-1]
    return "/".join(dir_parts)


def analyze_repository_structure(
    repo_root: str,
    files: List[Any],
    symbols: List[Any],
) -> Dict[str, Any]:
    """Analyze directory hierarchy, modules, entry points, tests, and configuration files."""
    directories: Set[str] = set()
    modules_map: Dict[str, List[str]] = defaultdict(list)
    entry_points: List[Dict[str, Any]] = []
    test_files: List[str] = []
    config_files: List[str] = []
    language_counts: Dict[str, int] = defaultdict(int)
    total_bytes = 0

    sym_by_file: Dict[str, List[Any]] = defaultdict(list)
    for s in symbols:
        fp = getattr(s, "file_path", "")
        if fp:
            sym_by_file[fp.replace("\\", "/")].append(s)

    for f in files:
        rel_p = (getattr(f, "file_path", None) or getattr(f, "relative_path", "")).replace("\\", "/")
        size = getattr(f, "size_bytes", 0) or 0
        lang = getattr(f, "language", "unknown") or "unknown"
        total_bytes += size
        language_counts[lang] += 1

        parts = rel_p.split("/")
        if len(parts) > 1:
            for i in range(1, len(parts)):
                directories.add("/".join(parts[:i]))

        mod = _get_module_name(rel_p, lang)
        modules_map[mod].append(rel_p)

        base_name = parts[-1]

        # Test files identification
        if (
            "test" in rel_p.lower()
            or base_name.startswith("test_")
            or base_name.endswith(("_test.py", ".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx", "_test.go", "Test.java"))
        ):
            test_files.append(rel_p)

        # Config / Manifests identification
        if base_name in KNOWN_MANIFEST_FILENAMES or rel_p.startswith((".github/", "config/")):
            config_files.append(rel_p)

        # Entry points identification
        is_entry = False
        entry_reason = ""
        if base_name in KNOWN_ENTRY_POINT_FILENAMES:
            is_entry = True
            entry_reason = f"Standard entry point file name ({base_name})"
        elif rel_p.endswith(("/page.tsx", "/page.jsx", "/route.ts", "/route.js")):
            is_entry = True
            entry_reason = "Framework route / page handler"

        file_syms = sym_by_file.get(rel_p, [])
        for s in file_syms:
            s_name = getattr(s, "symbol_name", "")
            if s_name == "main":
                is_entry = True
                entry_reason = "Contains main() function entry"
                break

        if is_entry:
            entry_points.append({
                "file_path": rel_p,
                "reason": entry_reason,
                "symbols_count": len(file_syms),
            })

    # Count language-aware callable symbols (functions + methods) and declared types (classes)
    total_functions = sum(
        1 for s in symbols
        if getattr(s, "symbol_type", "") in ("function", "method")
    )
    total_classes = sum(
        1 for s in symbols
        if getattr(s, "symbol_type", "") == "class"
    )

    # Build modules summary
    modules_summary = []
    for mod_name, mod_files in sorted(modules_map.items()):
        mod_symbols = [s for f in mod_files for s in sym_by_file.get(f, [])]
        mod_sym_count = len(mod_symbols)
        mod_fn_count = sum(1 for s in mod_symbols if getattr(s, "symbol_type", "") in ("function", "method"))
        mod_cls_count = sum(1 for s in mod_symbols if getattr(s, "symbol_type", "") == "class")
        modules_summary.append({
            "module_name": mod_name,
            "files_count": len(mod_files),
            "symbols_count": mod_sym_count,
            "functions_count": mod_fn_count,
            "classes_count": mod_cls_count,
            "files": sorted(mod_files),
        })

    # Build hierarchical directory tree for frontend DirectoryTreeItem
    tree_root: Dict[str, Any] = {
        "name": "root",
        "type": "directory",
        "path": "",
        "children": [],
    }
    dir_nodes: Dict[str, Dict[str, Any]] = {"": tree_root}

    for f in sorted(
        files,
        key=lambda x: (getattr(x, "file_path", None) or getattr(x, "relative_path", "")).replace("\\", "/")
    ):
        rel_p = (getattr(f, "file_path", None) or getattr(f, "relative_path", "")).replace("\\", "/")
        if not rel_p:
            continue
        size = getattr(f, "size_bytes", 0) or 0
        lang = getattr(f, "language", None)
        parts = rel_p.split("/")

        # Ensure all intermediate parent directory nodes exist
        curr_path = ""
        for p in parts[:-1]:
            parent_path = curr_path
            curr_path = f"{curr_path}/{p}" if curr_path else p
            if curr_path not in dir_nodes:
                new_dir_node = {
                    "name": p,
                    "type": "directory",
                    "path": curr_path,
                    "children": [],
                }
                dir_nodes[curr_path] = new_dir_node
                dir_nodes[parent_path]["children"].append(new_dir_node)

        # File leaf node
        file_node: Dict[str, Any] = {
            "name": parts[-1],
            "type": "file",
            "path": rel_p,
            "size": size,
        }
        if lang and lang != "unknown":
            file_node["language"] = lang
        parent_dir_path = "/".join(parts[:-1])
        dir_nodes[parent_dir_path]["children"].append(file_node)

    return {
        "total_files": len(files),
        "total_directories": len(directories),
        "total_modules": len(modules_summary),
        "total_functions": total_functions,
        "total_classes": total_classes,
        "total_bytes": total_bytes,
        "languages": dict(language_counts),
        "modules": modules_summary,
        "entry_points": entry_points,
        "test_files_count": len(test_files),
        "test_files": sorted(test_files),
        "config_files_count": len(config_files),
        "config_files": sorted(config_files),
        "directory_tree": tree_root,
    }


# ---------------------------------------------------------------------------
# 2. Module Dependency & Circularity Analysis
# ---------------------------------------------------------------------------

def build_module_graph(
    symbols: List[Any],
    dependencies: List[Any],
) -> Tuple[nx.DiGraph, Dict[str, Any]]:
    """Build a coarse-grained module-level dependency graph from code symbols and dependencies.

    Returns:
        (nx.DiGraph, module_coupling_dict)
    """
    sym_to_module: Dict[str, str] = {}
    for s in symbols:
        fp = getattr(s, "file_path", "")
        sym_id = getattr(s, "id", "")
        if sym_id and fp:
            sym_to_module[sym_id] = _get_module_name(fp)

    module_graph = nx.DiGraph()

    # Initialize all modules as nodes
    for mod in sym_to_module.values():
        if not module_graph.has_node(mod):
            module_graph.add_node(mod)

    # Edge aggregation: caller_module -> callee_module
    edge_weights: Dict[Tuple[str, str], int] = defaultdict(int)
    for d in dependencies:
        c_id = getattr(d, "caller_id", "")
        t_id = getattr(d, "callee_id", "")
        caller_mod = sym_to_module.get(c_id)
        callee_mod = sym_to_module.get(t_id)

        if caller_mod and callee_mod and caller_mod != callee_mod:
            edge_weights[(caller_mod, callee_mod)] += 1

    for (c_mod, t_mod), weight in edge_weights.items():
        module_graph.add_edge(c_mod, t_mod, weight=weight)

    # Compute Coupling Metrics
    coupling: Dict[str, Dict[str, Any]] = {}
    for node in module_graph.nodes:
        ca = module_graph.in_degree(node)  # Afferent coupling (who depends on me)
        ce = module_graph.out_degree(node) # Efferent coupling (who I depend on)
        instability = (ce / (ca + ce)) if (ca + ce) > 0 else 0.0

        coupling[node] = {
            "afferent_coupling": ca,
            "efferent_coupling": ce,
            "instability": round(instability, 3),
            "depends_on": [target for _, target in module_graph.out_edges(node)],
            "depended_on_by": [source for source, _ in module_graph.in_edges(node)],
        }

    return module_graph, coupling


def detect_circular_dependencies(
    module_graph: nx.DiGraph,
    max_cycles: int = 50,
) -> List[Dict[str, Any]]:
    """Detect circular dependencies among modules using strongly connected components and simple cycles."""
    cycles: List[Dict[str, Any]] = []

    # Filter to subgraphs with SCC size > 1
    sccs = [scc for scc in nx.strongly_connected_components(module_graph) if len(scc) > 1]
    if not sccs:
        return []

    cycle_set = set()
    for scc in sccs:
        subgraph = module_graph.subgraph(scc)
        try:
            # Deterministic, bounded cycle search
            for cycle in nx.simple_cycles(subgraph):
                if len(cycle) >= 2:
                    # Normalize cycle rotation to avoid duplicate cycle representations
                    min_idx = cycle.index(min(cycle))
                    norm_cycle = cycle[min_idx:] + cycle[:min_idx]
                    cycle_tuple = tuple(norm_cycle)
                    if cycle_tuple not in cycle_set:
                        cycle_set.add(cycle_tuple)
                        full_path = norm_cycle + [norm_cycle[0]]
                        cycles.append({
                            "modules": norm_cycle,
                            "length": len(norm_cycle),
                            "path_display": " -> ".join(full_path),
                            "severity": "high" if len(norm_cycle) == 2 else "medium",
                        })
                        if len(cycles) >= max_cycles:
                            break
        except Exception as exc:
            logger.warning("Error computing simple cycles: %s", exc)

    return cycles


# ---------------------------------------------------------------------------
# 3. Full Repository Architecture & Quality Orchestration
# ---------------------------------------------------------------------------

def run_repository_architecture_analysis(repo_id: str, db: Any) -> Any:
    """Run full deterministic architecture, complexity, duplication, and smell analysis on an indexed repository."""
    import uuid
    from datetime import datetime
    from app.models.repository import Repository
    from app.models.repository_file import RepositoryFile
    from app.models.code_symbol import CodeSymbol
    from app.models.dependency import Dependency
    from app.models.code_smell import CodeSmell
    from app.models.architecture_report import ArchitectureReport
    from app.services.complexity_service import analyze_symbol_complexity
    from app.services.duplication_service import detect_code_duplication
    from app.services.smell_detector import detect_code_smells
    from app.services.maintainability_index import calculate_maintainability_metrics

    repo = db.query(Repository).filter_by(id=repo_id).first()
    if not repo:
        raise ValueError(f"Repository {repo_id} not found")

    files = db.query(RepositoryFile).filter_by(repository_id=repo_id).all()
    symbols = db.query(CodeSymbol).filter_by(repository_id=repo_id).all()
    dependencies = db.query(Dependency).filter_by(repository_id=repo_id).all()

    # 1. Structure Analysis
    structure_summary = analyze_repository_structure(repo.local_path, files, symbols)

    # 2. Module Graph & Circularity
    module_graph, module_coupling = build_module_graph(symbols, dependencies)
    circular_deps = detect_circular_dependencies(module_graph)

    # 3. Read file contents for duplication and complexity analysis
    file_contents: Dict[str, str] = {}
    for f in files:
        full_path = os.path.join(repo.local_path, f.file_path)
        if os.path.isfile(full_path):
            try:
                with open(full_path, "r", encoding="utf-8", errors="replace") as fh:
                    file_contents[f.file_path] = fh.read()
            except Exception as e:
                logger.warning("Could not read file %s for quality analysis: %s", full_path, e)

    # 4. Complexity Analysis
    symbol_complexities: Dict[str, Dict[str, Any]] = {}
    complexity_list: List[Dict[str, Any]] = []
    for s in symbols:
        file_lang = repo.language or "python"
        src = s.source_code or file_contents.get(s.file_path)
        comp = analyze_symbol_complexity(s, source_code=src, language=file_lang)
        symbol_complexities[s.id] = comp
        complexity_list.append(comp)

    # 5. Duplication Analysis
    duplication_summary = detect_code_duplication(file_contents, min_lines=6)

    # 6. Code Smell Detection
    smells = detect_code_smells(
        symbols=symbols,
        dependencies=dependencies,
        symbol_complexities=symbol_complexities,
        module_coupling=module_coupling,
        circular_dependencies=circular_deps,
    )

    # 7. Maintainability Metrics
    total_loc = sum(len(c.splitlines()) for c in file_contents.values())
    maintainability = calculate_maintainability_metrics(
        total_files=len(files),
        total_loc=total_loc,
        symbols_count=len(symbols),
        complexity_list=complexity_list,
        module_coupling=module_coupling,
        circular_dependencies=circular_deps,
        duplication_summary=duplication_summary,
        smells_list=smells,
        primary_language=repo.language or "python",
    )

    # 8. Persist CodeSmell records (clean previous)
    db.query(CodeSmell).filter_by(repository_id=repo_id).delete(synchronize_session=False)
    for sm in smells:
        db.add(
            CodeSmell(
                id=str(uuid.uuid4()),
                repository_id=repo_id,
                file_path=sm["file_path"],
                symbol_name=sm.get("symbol_name"),
                start_line=sm.get("start_line"),
                end_line=sm.get("end_line"),
                smell_type=sm["smell_type"],
                severity=sm["severity"],
                message=sm["message"],
                evidence=sm.get("evidence"),
            )
        )

    # 9. Persist ArchitectureReport (clean previous or update)
    db.query(ArchitectureReport).filter_by(repository_id=repo_id).delete(synchronize_session=False)
    report = ArchitectureReport(
        id=str(uuid.uuid4()),
        repository_id=repo_id,
        commit_sha=repo.commit_sha,
        maintainability_index=maintainability["maintainability_index"],
        maintainability_rating=maintainability["maintainability_rating"],
        structure_summary=structure_summary,
        module_coupling=module_coupling,
        circular_dependencies=circular_deps,
        complexity_summary=maintainability["complexity_metrics"],
        duplication_summary=duplication_summary,
        smells_count=len(smells),
    )
    db.add(report)
    db.commit()
    db.refresh(report)

    return report
