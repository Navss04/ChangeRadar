"""Tests for file scanner and indexing service."""

import pytest
from pathlib import Path
from app.services.indexing_service import IndexingService


def test_scan_files_and_exclude_ignored(tmp_path):
    # Setup dummy project directory
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "main.py").write_text("def hello(): return 'world'\n", encoding="utf-8")
    (src_dir / "utils.py").write_text("x = 42\n", encoding="utf-8")

    # Ignored folders
    venv_dir = tmp_path / ".venv" / "lib"
    venv_dir.mkdir(parents=True)
    (venv_dir / "hidden.py").write_text("ignored = True\n", encoding="utf-8")

    pycache_dir = tmp_path / "__pycache__"
    pycache_dir.mkdir()
    (pycache_dir / "cached.py").write_text("cached = True\n", encoding="utf-8")

    service = IndexingService()
    scanned = service.scan_files(local_path=str(tmp_path), commit_sha="commit123")

    assert len(scanned) == 2
    rel_paths = [f.relative_path for f in scanned]
    assert "src/main.py" in rel_paths
    assert "src/utils.py" in rel_paths
    assert not any(".venv" in p for p in rel_paths)
    assert not any("__pycache__" in p for p in rel_paths)

    # Check content hash
    main_file = next(f for f in scanned if f.relative_path == "src/main.py")
    assert len(main_file.content_hash) == 64
    assert main_file.commit_sha == "commit123"
