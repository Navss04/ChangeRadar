"""Diff parsing service: extracts modified files and line ranges from git diffs."""

import logging
import re
from typing import Any

from app.core.exceptions import ChangeRadarException

logger = logging.getLogger(__name__)

# Pattern for unified diff hunk header: @@ -old_start,old_count +new_start,new_count @@
# Note: old_count or new_count can be omitted when count is 1 (e.g. @@ -10 +10,2 @@)
HUNK_PATTERN = re.compile(r"^@@\s+-(\d+)(?:,(\d+))?\s+\+(\d+)(?:,(\d+))?\s+@@")
DIFF_FILE_HEADER = re.compile(r"^diff --git a/(.+) b/(.+)$")
RENAME_FROM_HEADER = re.compile(r"^rename from (.+)$")
RENAME_TO_HEADER = re.compile(r"^rename to (.+)$")
DELETED_FILE_HEADER = re.compile(r"^deleted file mode")
NEW_FILE_HEADER = re.compile(r"^new file mode")


def parse_unified_diff_detailed(diff_text: str) -> dict[str, dict[str, Any]]:
    """Parse unified diff text into rich per-file metadata including old and new line ranges.

    Accurately distinguishes added, deleted, and modified line ranges without
    creating phantom line overlaps when lines are purely added or deleted.

    Returns dict mapping file_path -> {
        "file_path": str,
        "old_path": str | None,
        "new_line_ranges": list[tuple[int, int]],
        "old_line_ranges": list[tuple[int, int]],
        "hunks": list[dict[str, Any]],
        "is_new": bool,
        "is_deleted": bool,
        "is_renamed": bool,
    }
    """
    file_details: dict[str, dict[str, Any]] = {}
    current_key: str | None = None
    current_hunk: dict[str, Any] | None = None

    for line in diff_text.splitlines():
        file_match = DIFF_FILE_HEADER.match(line)
        if file_match:
            old_p = file_match.group(1).replace("\\", "/")
            new_p = file_match.group(2).replace("\\", "/")
            current_key = new_p
            current_hunk = None
            if current_key not in file_details:
                file_details[current_key] = {
                    "file_path": new_p,
                    "old_path": old_p if old_p != new_p else None,
                    "new_line_ranges": [],
                    "old_line_ranges": [],
                    "hunks": [],
                    "is_new": False,
                    "is_deleted": False,
                    "is_renamed": old_p != new_p,
                }
            continue

        if not current_key or current_key not in file_details:
            continue

        info = file_details[current_key]

        if DELETED_FILE_HEADER.match(line):
            info["is_deleted"] = True
            continue

        if NEW_FILE_HEADER.match(line):
            info["is_new"] = True
            continue

        ren_from = RENAME_FROM_HEADER.match(line)
        if ren_from:
            info["old_path"] = ren_from.group(1).strip().replace("\\", "/")
            info["is_renamed"] = True
            continue

        ren_to = RENAME_TO_HEADER.match(line)
        if ren_to:
            info["is_renamed"] = True
            continue

        hunk_match = HUNK_PATTERN.match(line)
        if hunk_match:
            old_start = int(hunk_match.group(1))
            old_count_str = hunk_match.group(2)
            old_count = int(old_count_str) if old_count_str is not None else 1

            new_start = int(hunk_match.group(3))
            new_count_str = hunk_match.group(4)
            new_count = int(new_count_str) if new_count_str is not None else 1

            # Only append actual modified/added line spans in new version
            new_r = (new_start, new_start + new_count - 1) if new_count > 0 else None
            if new_r:
                info["new_line_ranges"].append(new_r)

            # Only append actual modified/deleted line spans in old version
            old_r = (old_start, old_start + old_count - 1) if old_count > 0 else None
            if old_r:
                info["old_line_ranges"].append(old_r)

            current_hunk = {
                "old_start": old_start,
                "old_count": old_count,
                "new_start": new_start,
                "new_count": new_count,
                "old_range": old_r,
                "new_range": new_r,
                "added_lines": [],
                "deleted_lines": [],
            }
            info["hunks"].append(current_hunk)
            continue

        if current_hunk is not None:
            if line.startswith("+") and not line.startswith("+++"):
                current_hunk["added_lines"].append(line[1:])
            elif line.startswith("-") and not line.startswith("---"):
                current_hunk["deleted_lines"].append(line[1:])

    # Merge consecutive/overlapping ranges for each file
    for fpath, info in file_details.items():
        for r_key in ("new_line_ranges", "old_line_ranges"):
            raw_ranges = info[r_key]
            if not raw_ranges:
                continue
            sorted_ranges = sorted(raw_ranges, key=lambda r: r[0])
            merged: list[tuple[int, int]] = [sorted_ranges[0]]
            for start, end in sorted_ranges[1:]:
                last_start, last_end = merged[-1]
                if start <= last_end + 1:
                    merged[-1] = (last_start, max(last_end, end))
                else:
                    merged.append((start, end))
            info[r_key] = merged

    return file_details


def parse_unified_diff(diff_text: str) -> dict[str, list[tuple[int, int]]]:
    """Parse unified diff text into a mapping of file_path -> list of (start_line, end_line).

    Line numbers are 1-based and correspond to the new (head) version of the file.
    """
    detailed = parse_unified_diff_detailed(diff_text)
    return {
        fpath: info["new_line_ranges"]
        for fpath, info in detailed.items()
        if info["new_line_ranges"]
    }


def get_git_diff_ranges(
    local_path: str, base_commit: str, head_commit: str
) -> dict[str, list[tuple[int, int]]]:
    """Execute git diff and return modified line ranges for each changed file."""
    import git

    try:
        repo = git.Repo(local_path)
        diff_text: str = repo.git.diff("-U0", "-M", base_commit, head_commit)
        return parse_unified_diff(diff_text)
    except git.exc.GitCommandError as exc:
        raise ChangeRadarException(f"Git diff failed between {base_commit} and {head_commit}: {exc}") from exc
    except Exception as exc:
        raise ChangeRadarException(f"Error computing diff ranges: {exc}") from exc


def get_git_diff_detailed(
    local_path: str, base_commit: str, head_commit: str
) -> dict[str, dict[str, Any]]:
    """Execute git diff and return detailed diff metadata for each changed file."""
    import git

    try:
        repo = git.Repo(local_path)
        diff_text: str = repo.git.diff("-U0", "-M", base_commit, head_commit)
        return parse_unified_diff_detailed(diff_text)
    except git.exc.GitCommandError as exc:
        raise ChangeRadarException(f"Git diff failed between {base_commit} and {head_commit}: {exc}") from exc
    except Exception as exc:
        raise ChangeRadarException(f"Error computing detailed diff: {exc}") from exc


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
