"""Diff parsing service: extracts modified files and line ranges from git diffs."""

import logging
import re
from typing import Any

from app.core.exceptions import ChangeRadarException

logger = logging.getLogger(__name__)

# Pattern for unified diff hunk header: @@ -old_start,old_count +new_start,new_count @@
# Note: old_count or new_count can be omitted when count is 1 (e.g. @@ -10 +10,2 @@)
HUNK_PATTERN = re.compile(r"^@@\s+-(?:\d+)(?:,\d+)?\s+\+(\d+)(?:,(\d+))?\s+@@")
DIFF_FILE_HEADER = re.compile(r"^diff --git a/(.+) b/(.+)$")


def parse_unified_diff(diff_text: str) -> dict[str, list[tuple[int, int]]]:
    """Parse unified diff text into a mapping of file_path -> list of (start_line, end_line).

    Line numbers are 1-based and correspond to the new (head) version of the file.
    """
    file_ranges: dict[str, list[tuple[int, int]]] = {}
    current_file: str | None = None

    for line in diff_text.splitlines():
        # Match diff header: diff --git a/path/to/file.py b/path/to/file.py
        file_match = DIFF_FILE_HEADER.match(line)
        if file_match:
            current_file = file_match.group(2)
            if current_file not in file_ranges:
                file_ranges[current_file] = []
            continue

        # Match hunk header: @@ -l,s +new_start,new_count @@
        hunk_match = HUNK_PATTERN.match(line)
        if hunk_match and current_file:
            new_start = int(hunk_match.group(1))
            new_count_str = hunk_match.group(2)
            new_count = int(new_count_str) if new_count_str is not None else 1

            if new_count == 0:
                # Deletion of lines with nothing added: associate change with new_start
                start_line = max(1, new_start)
                end_line = start_line
            else:
                start_line = new_start
                end_line = new_start + new_count - 1

            file_ranges[current_file].append((start_line, end_line))

    # Merge overlapping or contiguous ranges for each file
    merged: dict[str, list[tuple[int, int]]] = {}
    for fpath, ranges in file_ranges.items():
        if not ranges:
            continue
        sorted_ranges = sorted(ranges, key=lambda r: r[0])
        merged_ranges: list[tuple[int, int]] = [sorted_ranges[0]]
        for start, end in sorted_ranges[1:]:
            last_start, last_end = merged_ranges[-1]
            if start <= last_end + 1:
                merged_ranges[-1] = (last_start, max(last_end, end))
            else:
                merged_ranges.append((start, end))
        merged[fpath] = merged_ranges

    return merged


def get_git_diff_ranges(
    local_path: str, base_commit: str, head_commit: str
) -> dict[str, list[tuple[int, int]]]:
    """Execute git diff and return modified line ranges for each changed file."""
    import git

    try:
        repo = git.Repo(local_path)
        diff_text: str = repo.git.diff("-U0", base_commit, head_commit)
        return parse_unified_diff(diff_text)
    except git.exc.GitCommandError as exc:
        raise ChangeRadarException(f"Git diff failed between {base_commit} and {head_commit}: {exc}") from exc
    except Exception as exc:
        raise ChangeRadarException(f"Error computing diff ranges: {exc}") from exc


def match_symbols_to_line_ranges(
    symbols: list[Any], line_ranges: list[tuple[int, int]]
) -> list[Any]:
    """Identify which symbols overlap with any modified line ranges.

    Accepts CodeSymbol model instances or ParsedSymbol dataclasses.
    """
    matched: list[Any] = []
    for sym in symbols:
        start_line = getattr(sym, "start_line", 0)
        end_line = getattr(sym, "end_line", 0)

        for mod_start, mod_end in line_ranges:
            # Overlap condition: start_line <= mod_end and end_line >= mod_start
            if start_line <= mod_end and end_line >= mod_start:
                matched.append(sym)
                break

    return matched
