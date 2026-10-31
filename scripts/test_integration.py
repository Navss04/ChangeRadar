"""Standalone integration test script for ChangeRadar."""

import os
import sys

# Add project root to path
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)

from app.database import engine
from sqlalchemy import text
from app.services.parser_service import parse_python_file
from app.services.graph_service import DependencyGraph
from app.services.git_service import get_all_python_files


def run_checks():
    print("=" * 60)
    print("ChangeRadar Integration Self-Test")
    print("=" * 60)

    # 1. DB connection test
    print("\n1. Testing Database Connection...")
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        print("   [PASS] DB connection OK")
    except Exception as e:
        print(f"   [INFO] DB not available currently (expected if Docker/Postgres not running): {e}")

    # 2. Model imports test
    print("\n2. Testing ORM Model Imports...")
    try:
        from app.models import (
            User,
            Repository,
            CodeSymbol,
            Dependency,
            CodeChunk,
            AnalysisJob,
            ImpactFinding,
            Feedback,
        )
        print("   [PASS] Models OK (all 8 models loaded)")
    except Exception as e:
        print(f"   [FAIL] Model import failed: {e}")
        return False

    # 3. Parser on self
    print("\n3. Testing Parser on self (parser_service.py)...")
    target_file = os.path.join(ROOT_DIR, "app", "services", "parser_service.py")
    try:
        symbols = parse_python_file(target_file)
        print(f"   [PASS] Found {len(symbols)} symbols in parser_service.py:")
        for s in symbols[:6]:
            print(f"      - {s.symbol_type:10} | {s.name}")
        if len(symbols) > 6:
            print(f"      ... and {len(symbols) - 6} more")
    except Exception as e:
        print(f"   [FAIL] Parsing failed: {e}")
        return False

    # 4. Dependency graph round-trip
    print("\n4. Testing Dependency Graph Traversal...")
    try:
        g = DependencyGraph()
        g.add_symbol("sym_A", {"name": "func_a"})
        g.add_symbol("sym_B", {"name": "func_b"})
        g.add_symbol("sym_C", {"name": "func_c"})
        # A calls B, B calls C
        g.add_dependency("sym_A", "sym_B", "calls")
        g.add_dependency("sym_B", "sym_C", "calls")

        affected = g.get_affected_symbols(["sym_C"], depth=3)
        print(f"   Dependents of sym_C: {affected}")
        assert "sym_B" in affected and "sym_A" in affected
        print("   [PASS] Graph round-trip traversal OK")
    except Exception as e:
        print(f"   [FAIL] Graph test failed: {e}")
        return False

    # 5. Git / Python file crawler on codebase
    print("\n5. Testing Python File Crawler on project root...")
    try:
        py_files = get_all_python_files(ROOT_DIR)
        print(f"   [PASS] Found {len(py_files)} Python files in project.")
    except Exception as e:
        print(f"   [FAIL] File crawler failed: {e}")
        return False

    print("\n" + "=" * 60)
    print("ALL INTEGRATION CHECKS COMPLETED SUCCESSFULLY")
    print("=" * 60)
    return True


if __name__ == "__main__":
    success = run_checks()
    sys.exit(0 if success else 1)
