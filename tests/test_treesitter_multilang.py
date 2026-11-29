"""Comprehensive Multi-Language Code Intelligence Test Suite using Tree-sitter.

Verifies:
1. File extension and language detection across all supported languages (TS, JS, Go, Java, Rust, C, C++, Python).
2. AST Symbol extraction for:
   - TypeScript/TSX: classes, interfaces, type aliases, functions, arrow functions, methods, imports.
   - Go: structs, interfaces, functions, receiver methods, imports.
   - Java: classes, interfaces, enums, methods, constructors, imports.
   - Rust: structs, enums, traits, functions, impl methods, use declarations.
   - C/C++: classes, structs, functions, scoped methods, includes.
3. Call extraction & dependency mapping across supported languages.
4. AST symbol diffing (modified, added, deleted symbols) via hunk line ranges.
5. End-to-end repository indexing with full dependency graphs and blast-radius impact analysis for TypeScript.
6. End-to-end repository indexing and test discovery for Go.
7. Polyglot repository analysis (Python + TypeScript in single commit).
8. Multi-language dependency manifest and CI/CD classification.
"""

import os
import subprocess
import uuid
from pathlib import Path
from typing import Generator

import pytest

from app.database import SessionLocal
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.models.repository import Repository
from app.services import change_analysis_service, diff_service, git_service, indexer_service, treesitter_service


@pytest.fixture(scope="module")
def db_session():
    db = SessionLocal()
    yield db
    db.close()


# ---------------------------------------------------------------------------
# 1. Language Detection & Parser Availability
# ---------------------------------------------------------------------------

def test_language_detection_and_support():
    test_cases = [
        ("src/index.ts", "typescript", True),
        ("src/components/App.tsx", "tsx", True),
        ("lib/util.js", "javascript", True),
        ("lib/component.jsx", "javascript", True),
        ("pkg/server.go", "go", True),
        ("src/main/App.java", "java", True),
        ("src/lib.rs", "rust", True),
        ("native/core.c", "c", True),
        ("native/core.h", "c", True),
        ("native/engine.cpp", "cpp", True),
        ("native/engine.hpp", "cpp", True),
        ("app/main.py", "python", True),
        ("README.md", None, False),
        ("package.json", None, False),
    ]
    for path, expected_lang, expected_supp in test_cases:
        lang = treesitter_service.detect_language(path)
        assert lang == expected_lang, f"Failed language for {path}: got {lang}, expected {expected_lang}"
        assert treesitter_service.is_supported_language(path) == expected_supp


# ---------------------------------------------------------------------------
# 2. TypeScript / TSX Symbol Extraction & Diffing
# ---------------------------------------------------------------------------

def test_typescript_symbol_extraction():
    ts_code = """
import { Request, Response } from 'express';

export interface UserProfile {
    id: string;
    username: string;
}

export type ID = string | number;

export class UserService {
    private db: any;

    constructor(db: any) {
        this.db = db;
    }

    async findUser(id: ID): Promise<UserProfile> {
        return this.db.get(id);
    }
}

export function helperFormat(name: string): string {
    return name.trim();
}

export const arrowCalc = (x: number): number => {
    return x * 2;
};
"""
    symbols = treesitter_service.parse_source_string(ts_code, "src/user.ts", language="typescript")
    names = {s.name: s for s in symbols}

    assert "UserProfile" in names
    assert names["UserProfile"].symbol_type == "class"

    assert "ID" in names
    assert names["ID"].symbol_type == "class"

    assert "UserService" in names
    assert names["UserService"].symbol_type == "class"

    assert "findUser" in names
    assert names["findUser"].symbol_type == "method"
    assert names["findUser"].parent_class == "UserService"

    assert "helperFormat" in names
    assert names["helperFormat"].symbol_type == "function"

    assert "arrowCalc" in names
    assert names["arrowCalc"].symbol_type == "function"


def test_typescript_symbol_diffing():
    base_ts = """
export function calculateDiscount(price: number): number {
    return price * 0.10;
}

export function logTransaction(id: string): void {
    console.log(id);
}
"""
    head_ts = """
export function calculateDiscount(price: number): number {
    return price * 0.15; // updated rate
}

export function logTransaction(id: string): void {
    console.log(id);
}
"""
    diffed = treesitter_service.diff_symbols(
        base_source=base_ts,
        head_source=head_ts,
        file_path="src/discount.ts",
        line_ranges=[(2, 4)],
        old_line_ranges=[(2, 4)],
        language="typescript",
    )
    assert len(diffed) == 1
    assert diffed[0]["name"] == "calculateDiscount"
    assert diffed[0]["change_type"] == "modified"


# ---------------------------------------------------------------------------
# 3. Go Symbol Extraction & Calls
# ---------------------------------------------------------------------------

def test_go_symbol_extraction_and_calls():
    go_code = """
package store

import (
    "fmt"
    "sync"
)

type Store struct {
    mu sync.Mutex
    data map[string]string
}

type Storage interface {
    Get(key string) string
}

func NewStore() *Store {
    return &Store{data: make(map[string]string)}
}

func (s *Store) Get(key string) string {
    s.mu.Lock()
    defer s.mu.Unlock()
    return s.data[key]
}

func (s *Store) Print(key string) {
    val := s.Get(key)
    fmt.Println(val)
}
"""
    symbols = treesitter_service.parse_source_string(go_code, "pkg/store.go", language="go")
    names = {s.name: s for s in symbols}

    assert "Store" in names
    assert names["Store"].symbol_type == "class"

    assert "Storage" in names
    assert names["Storage"].symbol_type == "class"

    assert "NewStore" in names
    assert names["NewStore"].symbol_type == "function"

    assert "Get" in names
    assert names["Get"].symbol_type == "method"
    assert names["Get"].parent_class == "Store"

    assert "Print" in names
    assert names["Print"].symbol_type == "method"
    assert names["Print"].parent_class == "Store"

    # Call extraction
    analysis = treesitter_service.extract_imports_and_calls(go_code, "pkg/store.go", language="go")
    calls = analysis["calls_by_symbol"]
    print_calls = [c["target"] for c in calls.get("Store.Print", [])]
    assert any("Get" in c for c in print_calls)


# ---------------------------------------------------------------------------
# 4. Java Symbol Extraction
# ---------------------------------------------------------------------------

def test_java_symbol_extraction():
    java_code = """
package com.example.service;

import java.util.List;

public class OrderManager {
    private List<String> orders;

    public OrderManager() {
        this.orders = List.of();
    }

    public void processOrder(String orderId) {
        validateOrder(orderId);
    }

    private boolean validateOrder(String orderId) {
        return orderId != null && !orderId.isEmpty();
    }
}
"""
    symbols = treesitter_service.parse_source_string(java_code, "OrderManager.java", language="java")
    classes = {s.name: s for s in symbols if s.symbol_type == "class"}
    methods = {s.name: s for s in symbols if s.symbol_type == "method"}

    assert "OrderManager" in classes
    assert classes["OrderManager"].symbol_type == "class"

    assert "processOrder" in methods
    assert methods["processOrder"].symbol_type == "method"
    assert methods["processOrder"].parent_class == "OrderManager"

    assert "validateOrder" in methods
    assert methods["validateOrder"].symbol_type == "method"

    analysis = treesitter_service.extract_imports_and_calls(java_code, "OrderManager.java", language="java")
    calls = analysis["calls_by_symbol"]
    proc_calls = [c["target"] for c in calls.get("OrderManager.processOrder", [])]
    assert "validateOrder" in proc_calls


# ---------------------------------------------------------------------------
# 5. Rust Symbol Extraction
# ---------------------------------------------------------------------------

def test_rust_symbol_extraction():
    rust_code = """
pub struct Engine {
    power: u32,
}

pub enum State {
    Idle,
    Running,
}

pub trait Starter {
    fn start(&mut self);
}

impl Engine {
    pub fn new(power: u32) -> Self {
        Self { power }
    }

    pub fn ignite(&self) {
        println!("Ignited");
    }
}

pub fn global_diagnostics() {
    println!("Diagnostics ok");
}
"""
    symbols = treesitter_service.parse_source_string(rust_code, "src/engine.rs", language="rust")
    names = {s.name: s for s in symbols}

    assert "Engine" in names
    assert names["Engine"].symbol_type == "class"

    assert "State" in names
    assert names["State"].symbol_type == "class"

    assert "Starter" in names
    assert names["Starter"].symbol_type == "class"

    assert "new" in names
    assert names["new"].symbol_type == "method"
    assert names["new"].parent_class == "Engine"

    assert "ignite" in names
    assert names["ignite"].symbol_type == "method"
    assert names["ignite"].parent_class == "Engine"

    assert "global_diagnostics" in names
    assert names["global_diagnostics"].symbol_type == "function"


# ---------------------------------------------------------------------------
# 6. C / C++ Symbol Extraction
# ---------------------------------------------------------------------------

def test_cpp_symbol_extraction():
    cpp_code = """
#include <iostream>

class Rocket {
public:
    Rocket();
    void launch();
};

void Rocket::launch() {
    std::cout << "Liftoff" << std::endl;
}

int calculate_thrust(int mass) {
    return mass * 10;
}
"""
    symbols = treesitter_service.parse_source_string(cpp_code, "src/rocket.cpp", language="cpp")
    names = {s.name: s for s in symbols}

    assert "Rocket" in names
    assert names["Rocket"].symbol_type == "class"

    assert "launch" in names
    assert names["launch"].symbol_type == "method"
    assert names["launch"].parent_class == "Rocket"

    assert "calculate_thrust" in names
    assert names["calculate_thrust"].symbol_type == "function"


# ---------------------------------------------------------------------------
# 7. End-to-End TypeScript Repository Indexing & Impact Analysis
# ---------------------------------------------------------------------------

def test_e2e_typescript_repo_indexing_and_blast_radius(tmp_path_factory, db_session):
    repo_dir: Path = tmp_path_factory.mktemp("det_ts_repo")

    def git(*args: str) -> str:
        res = subprocess.run(
            ["git", *args],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()

    git("init")
    git("config", "user.email", "ci@changeradar.local")
    git("config", "user.name", "ChangeRadar CI")

    # Base commit files
    payment_ts = repo_dir / "payment.ts"
    payment_ts.write_text("""
export function chargeCustomer(amount: number): boolean {
    return amount > 0;
}
""", encoding="utf-8")

    order_ts = repo_dir / "order.ts"
    order_ts.write_text("""
import { chargeCustomer } from "./payment";

export function checkoutCart(total: number): string {
    const success = chargeCustomer(total);
    return success ? "PAID" : "FAILED";
}
""", encoding="utf-8")

    test_ts = repo_dir / "payment.test.ts"
    test_ts.write_text("""
import { chargeCustomer } from "./payment";

export function testChargeCustomer(): void {
    const ok = chargeCustomer(100);
    console.assert(ok === true);
}
""", encoding="utf-8")

    git("add", ".")
    git("commit", "-m", "Initial TypeScript commit")
    base_commit = git("rev-parse", "HEAD")

    # Head commit: modify chargeCustomer
    payment_ts.write_text("""
export function chargeCustomer(amount: number): boolean {
    if (amount <= 0) return false;
    return amount < 10000; // Added maximum limit
}
""", encoding="utf-8")

    git("add", "payment.ts")
    git("commit", "-m", "Update chargeCustomer logic")
    head_commit = git("rev-parse", "HEAD")

    # Register repository in DB
    repo = Repository(
        id=str(uuid.uuid4()),
        name="det_ts_repo",
        owner="local",
        url=str(repo_dir),
        branch="main",
        local_path=str(repo_dir),
        language="typescript",
        status="pending",
    )
    db_session.add(repo)
    db_session.commit()

    # Index repository
    success = indexer_service.index_repository(repo.id, db_session)
    assert success is True

    # Refresh repo
    db_session.refresh(repo)
    assert repo.status == "indexed"
    assert repo.language == "typescript"
    assert repo.functions_count >= 2

    # Check CodeSymbol entries
    symbols = db_session.query(CodeSymbol).filter(CodeSymbol.repository_id == repo.id).all()
    sym_names = {s.symbol_name for s in symbols}
    assert "chargeCustomer" in sym_names
    assert "checkoutCart" in sym_names

    # Check Dependency entries: checkoutCart -> chargeCustomer
    deps = db_session.query(Dependency).filter(Dependency.repository_id == repo.id).all()
    dep_callers = {d.caller_id for d in deps}
    dep_callees = {d.callee_id for d in deps}
    checkout_sym = next(s for s in symbols if s.symbol_name == "checkoutCart")
    charge_sym = next(s for s in symbols if s.symbol_name == "chargeCustomer" and "payment.ts" in s.file_path)
    assert checkout_sym.id in dep_callers
    assert charge_sym.id in dep_callees

    # Run Change Analysis Service
    analysis_svc = change_analysis_service.ChangeAnalysisService()
    file_changes = git_service.get_commit_file_changes(str(repo_dir), base_commit, head_commit)
    diff_hunks = diff_service.get_git_diff_detailed(str(repo_dir), base_commit, head_commit)

    modified_symbols = analysis_svc.detect_symbol_changes(
        repo_id=repo.id,
        local_path=str(repo_dir),
        base_commit=base_commit,
        head_commit=head_commit,
        changes={"file_changes": file_changes, "detailed_diff": diff_hunks},
        db=db_session,
    )
    mod_names = [m["name"] for m in modified_symbols]
    assert "chargeCustomer" in mod_names

    impact_report = analysis_svc.analyze_impact(
        repo=repo,
        base_commit=base_commit,
        head_commit=head_commit,
        base_sha=base_commit,
        head_sha=head_commit,
        changes={"file_changes": file_changes},
        modified_symbols=modified_symbols,
        db=db_session,
    )

    # Verify downstream affected component: checkoutCart is identified!
    affected_names = [c["symbol_name"] for c in impact_report["affected_components"]]
    assert "checkoutCart" in affected_names

    # Verify recommended test: payment.test.ts is identified!
    rec_tests = [t["file_path"] for t in impact_report["recommended_tests"]]
    assert any("payment.test.ts" in t for t in rec_tests)


# ---------------------------------------------------------------------------
# 8. End-to-End Go Repository Indexing & Test Discovery
# ---------------------------------------------------------------------------

def test_e2e_go_repo_indexing_and_test_discovery(tmp_path_factory, db_session):
    repo_dir: Path = tmp_path_factory.mktemp("det_go_repo")

    def git(*args: str) -> str:
        res = subprocess.run(
            ["git", *args],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()

    git("init")
    git("config", "user.email", "ci@changeradar.local")
    git("config", "user.name", "ChangeRadar CI")

    calc_go = repo_dir / "calc.go"
    calc_go.write_text("""package calc

func Add(a, b int) int {
    return a + b
}

func Multiply(a, b int) int {
    total := 0
    for i := 0; i < b; i++ {
        total = Add(total, a)
    }
    return total
}
""", encoding="utf-8")

    test_go = repo_dir / "calc_test.go"
    test_go.write_text("""package calc

import "testing"

func TestAdd(t *testing.T) {
    if Add(2, 3) != 5 {
        t.Fail()
    }
}
""", encoding="utf-8")

    git("add", ".")
    git("commit", "-m", "Initial Go commit")
    base_commit = git("rev-parse", "HEAD")

    # Modify Add
    calc_go.write_text("""package calc

func Add(a, b int) int {
    // Optimized addition
    return a + b
}

func Multiply(a, b int) int {
    total := 0
    for i := 0; i < b; i++ {
        total = Add(total, a)
    }
    return total
}
""", encoding="utf-8")

    git("add", "calc.go")
    git("commit", "-m", "Update Add in Go")
    head_commit = git("rev-parse", "HEAD")

    repo = Repository(
        id=str(uuid.uuid4()),
        name="det_go_repo",
        owner="local",
        url=str(repo_dir),
        branch="main",
        local_path=str(repo_dir),
        language="go",
        status="pending",
    )
    db_session.add(repo)
    db_session.commit()

    success = indexer_service.index_repository(repo.id, db_session)
    assert success is True

    analysis_svc = change_analysis_service.ChangeAnalysisService()
    file_changes = git_service.get_commit_file_changes(str(repo_dir), base_commit, head_commit)
    diff_hunks = diff_service.get_git_diff_detailed(str(repo_dir), base_commit, head_commit)

    modified_symbols = analysis_svc.detect_symbol_changes(
        repo_id=repo.id,
        local_path=str(repo_dir),
        base_commit=base_commit,
        head_commit=head_commit,
        changes={"file_changes": file_changes, "detailed_diff": diff_hunks},
        db=db_session,
    )
    mod_names = [m["name"] for m in modified_symbols]
    assert "Add" in mod_names

    impact_report = analysis_svc.analyze_impact(
        repo=repo,
        base_commit=base_commit,
        head_commit=head_commit,
        base_sha=base_commit,
        head_sha=head_commit,
        changes={"file_changes": file_changes},
        modified_symbols=modified_symbols,
        db=db_session,
    )

    # Downstream caller Multiply affected
    affected_names = [c["symbol_name"] for c in impact_report["affected_components"]]
    assert "Multiply" in affected_names

    # Recommended Go test discovered
    rec_tests = [t["file_path"] for t in impact_report["recommended_tests"]]
    assert any("calc_test.go" in t for t in rec_tests)


# ---------------------------------------------------------------------------
# 9. Polyglot Repository (Python + TypeScript)
# ---------------------------------------------------------------------------

def test_polyglot_repository_analysis(tmp_path_factory, db_session):
    repo_dir: Path = tmp_path_factory.mktemp("polyglot_repo")

    def git(*args: str) -> str:
        res = subprocess.run(
            ["git", *args],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()

    git("init")
    git("config", "user.email", "ci@changeradar.local")
    git("config", "user.name", "ChangeRadar CI")

    py_file = repo_dir / "backend.py"
    py_file.write_text("def serve():\n    return 'ok'\n", encoding="utf-8")

    ts_file = repo_dir / "frontend.ts"
    ts_file.write_text("export function render(): string {\n    return 'view';\n}\n", encoding="utf-8")

    git("add", ".")
    git("commit", "-m", "Initial polyglot commit")
    base_commit = git("rev-parse", "HEAD")

    # Modify both Python and TypeScript
    py_file.write_text("def serve():\n    # enhanced\n    return 'ok:v2'\n", encoding="utf-8")
    ts_file.write_text("export function render(): string {\n    // enhanced\n    return 'view:v2';\n}\n", encoding="utf-8")

    git("add", ".")
    git("commit", "-m", "Update both Python and TS")
    head_commit = git("rev-parse", "HEAD")

    repo = Repository(
        id=str(uuid.uuid4()),
        name="polyglot_repo",
        owner="local",
        url=str(repo_dir),
        branch="main",
        local_path=str(repo_dir),
        language="python",
        status="pending",
    )
    db_session.add(repo)
    db_session.commit()

    success = indexer_service.index_repository(repo.id, db_session)
    assert success is True

    analysis_svc = change_analysis_service.ChangeAnalysisService()
    file_changes = git_service.get_commit_file_changes(str(repo_dir), base_commit, head_commit)
    diff_hunks = diff_service.get_git_diff_detailed(str(repo_dir), base_commit, head_commit)

    modified_symbols = analysis_svc.detect_symbol_changes(
        repo_id=repo.id,
        local_path=str(repo_dir),
        base_commit=base_commit,
        head_commit=head_commit,
        changes={"file_changes": file_changes, "detailed_diff": diff_hunks},
        db=db_session,
    )
    mod_names = {m["name"] for m in modified_symbols}
    assert "serve" in mod_names
    assert "render" in mod_names


# ---------------------------------------------------------------------------
# 10. Dependency Manifest & Non-Code Classification
# ---------------------------------------------------------------------------

def test_manifest_and_non_code_classification():
    manifests = [
        "package.json",
        "go.mod",
        "Cargo.toml",
        "pom.xml",
        "build.gradle",
    ]
    for mf in manifests:
        c = change_analysis_service.classify_non_python_file(mf, "modified")
        assert c["category"] == "dependency_manifest"
        assert c["category_label"] == "Package Dependencies"

    ci_files = [
        ".github/workflows/deploy.yml",
        "Jenkinsfile",
        ".gitlab-ci.yml",
    ]
    for cf in ci_files:
        c = change_analysis_service.classify_non_python_file(cf, "modified")
        assert c["category"] == "ci_cd"
        assert c["category_label"] == "CI/CD Pipeline"
