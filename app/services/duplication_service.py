"""Deterministic code duplication detection service avoiding trivial boilerplate."""

import hashlib
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple


def _tokenize_and_normalize_line(line: str) -> Optional[str]:
    """Normalize a code line, removing comments and trivial whitespace. Returns None if trivial."""
    # Strip comments
    line = re.sub(r"//.*$", "", line)
    line = re.sub(r"#.*$", "", line)
    line = re.sub(r"/\*.*?\*/", "", line)
    clean = line.strip()

    if not clean:
        return None

    # Filter trivial boilerplate lines that naturally repeat in normal code
    trivial_exact = {
        "{", "}", "};", "});", "},", "]", ");", "(", ")", "return", "return;", "return null;",
        "return false;", "return true;", "return 0;", "break;", "continue;", "pass", "import",
        "export {};", "package main"
    }
    if clean in trivial_exact:
        return None

    if clean.startswith(("import ", "from ", "package ", "use ", "#include", "//", "/*", "*")):
        return None

    # Normalize variable identifiers and strings for Type-2 clone detection
    # Keep control structures and keywords: if, for, while, return, class, func, etc.
    norm = re.sub(r'"[^"]*"', '""', clean)
    norm = re.sub(r"'[^']*'", "''", norm)
    norm = re.sub(r"\s+", " ", norm)
    return norm


def detect_code_duplication(
    file_contents: Dict[str, str],
    min_lines: int = 6,
    max_groups: int = 50,
) -> Dict[str, Any]:
    """Detect duplicated code blocks across repository files deterministically.

    Args:
        file_contents: mapping of rel_path -> file_text
        min_lines: minimum non-trivial consecutive lines to consider a clone (default 6)
        max_groups: maximum number of duplicate groups to report

    Returns:
        Summary dict containing duplication percentage, blocks count, and clone locations.
    """
    total_code_lines = 0
    # Map normalized block hash -> list of (file_path, start_line, end_line, snippet)
    block_index: Dict[str, List[Tuple[str, int, int]]] = defaultdict(list)
    file_normalized_lines: Dict[str, List[Tuple[int, str]]] = {}

    for f_path, content in file_contents.items():
        raw_lines = content.splitlines()
        total_code_lines += len(raw_lines)

        norm_entries: List[Tuple[int, str]] = []
        for line_no, raw_line in enumerate(raw_lines, start=1):
            norm_line = _tokenize_and_normalize_line(raw_line)
            if norm_line:
                norm_entries.append((line_no, norm_line))

        file_normalized_lines[f_path] = norm_entries

        # Extract sliding windows of size min_lines
        if len(norm_entries) >= min_lines:
            for i in range(len(norm_entries) - min_lines + 1):
                window = norm_entries[i : i + min_lines]
                window_tokens = [item[1] for item in window]
                # Combine normalized lines and hash
                combined = "\n".join(window_tokens)
                h = hashlib.sha256(combined.encode("utf-8")).hexdigest()[:16]

                start_line = window[0][0]
                end_line = window[-1][0]
                block_index[h].append((f_path, start_line, end_line))

    # Identify duplicate groups (hash appearing in 2+ locations)
    duplicate_groups = []
    duplicated_line_set: set[Tuple[str, int]] = set()

    # Sort hashes for deterministic reporting
    for h, occurrences in sorted(block_index.items(), key=lambda x: -len(x[1])):
        # Deduplicate occurrences in the same file that overlap
        unique_occ: List[Tuple[str, int, int]] = []
        for occ in occurrences:
            if not any(occ[0] == u[0] and abs(occ[1] - u[1]) < min_lines for u in unique_occ):
                unique_occ.append(occ)

        if len(unique_occ) >= 2:
            duplicate_groups.append({
                "clone_hash": h,
                "lines_count": min_lines,
                "occurrences_count": len(unique_occ),
                "occurrences": [
                    {
                        "file_path": fp,
                        "start_line": sl,
                        "end_line": el,
                    }
                    for fp, sl, el in unique_occ
                ]
            })

            for fp, sl, el in unique_occ:
                for ln in range(sl, el + 1):
                    duplicated_line_set.add((fp, ln))

            if len(duplicate_groups) >= max_groups:
                break

    dup_lines_count = len(duplicated_line_set)
    duplication_pct = (dup_lines_count / total_code_lines * 100.0) if total_code_lines > 0 else 0.0

    return {
        "total_source_lines": total_code_lines,
        "duplicated_lines_count": dup_lines_count,
        "duplication_percentage": round(duplication_pct, 2),
        "duplicate_groups_count": len(duplicate_groups),
        "duplicate_groups": duplicate_groups,
    }
