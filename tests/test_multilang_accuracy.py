"""Tests for multi-language dependency and impact analysis accuracy.

Phase 15:
- 15.1 TypeScript / JavaScript: tsconfig path aliases, barrel re-exports, class inheritance.
"""

import os
import shutil
import tempfile
import uuid
from pathlib import Path

import git
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.models.repository import Repository
from app.services import indexer_service, treesitter_service
from app.services.graph_service import DependencyGraph


@pytest.fixture
def db_session():
    """Create an isolated in-memory SQLite database session."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


def test_ts_treesitter_extraction():
    """Test AST extraction of re-exports and class heritage in TypeScript."""
    code = """
    export interface Greeter {
        greet(): string;
    }

    export class BaseGreeter implements Greeter {
        greet(): string {
            return "hello";
        }
    }

    export class CustomGreeter extends BaseGreeter {
        welcome(): string {
            return this.greet();
        }
    }

    export * from './other';
    export { helper as myHelper } from './utils';
    """
    res = treesitter_service.extract_imports_and_calls(code, file_path="greeter.ts", language="typescript")
    assert "BaseGreeter" in res["heritage"]
    assert "Greeter" in res["heritage"]["BaseGreeter"]["implements"]
    assert "CustomGreeter" in res["heritage"]
    assert res["heritage"]["CustomGreeter"]["extends"] == "BaseGreeter"

    # Re-exports
    reexports = res["reexports"]
    assert any(r["type"] == "all" and r["source"] == "./other" for r in reexports)
    assert any(r["type"] == "named" and r["name"] == "helper" and r["export_name"] == "myHelper" and r["source"] == "./utils" for r in reexports)


def test_ts_path_aliases_and_barrel_resolution(db_session, monkeypatch):
    """Test tsconfig path aliases and barrel re-exports indexing end-to-end."""
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setattr("app.services.indexer_service.index_symbol_chunks", lambda **kwargs: None)

    temp_dir = tempfile.mkdtemp()
    try:
        root = Path(temp_dir)

        # 1. tsconfig.json with path aliases
        tsconfig = """
        {
          "compilerOptions": {
            "baseUrl": ".",
            "paths": {
              "@/*": ["src/*"]
            }
          }
        }
        """
        (root / "tsconfig.json").write_text(tsconfig, encoding="utf-8")

        src_dir = root / "src"
        src_dir.mkdir(parents=True, exist_ok=True)
        components_dir = src_dir / "components"
        components_dir.mkdir(parents=True, exist_ok=True)

        # 2. Leaf file: src/components/Button.tsx
        button_code = """
        export function Button() {
            return "Click Me";
        }
        """
        (components_dir / "Button.tsx").write_text(button_code, encoding="utf-8")

        # 3. Barrel file: src/components/index.ts
        barrel_code = """
        export * from './Button';
        """
        (components_dir / "index.ts").write_text(barrel_code, encoding="utf-8")

        # 4. Caller file: src/App.tsx using @/components alias
        app_code = """
        import { Button } from '@/components';

        export function App() {
            return Button();
        }
        """
        (src_dir / "App.tsx").write_text(app_code, encoding="utf-8")

        # Initialize git repo locally
        git_repo = git.Repo.init(str(root))
        git_repo.git.add(A=True)
        git_repo.index.commit("Initial commit")

        # Create repo record
        repo = Repository(
            id=str(uuid.uuid4()),
            name="test-ts-repo",
            url=str(root),
            local_path=str(root),
            status="pending",
        )
        db_session.add(repo)
        db_session.commit()

        # Run index_repository
        success = indexer_service.index_repository(repo.id, db=db_session)
        assert success is True

        # Verify dependencies
        deps = db_session.query(Dependency).filter_by(repository_id=repo.id).all()
        symbols = {s.id: s for s in db_session.query(CodeSymbol).filter_by(repository_id=repo.id).all()}

        # Verify that App calls Button
        app_sym = next((s for s in symbols.values() if s.symbol_name == "App" and s.symbol_type == "function"), None)
        button_sym = next((s for s in symbols.values() if s.symbol_name == "Button" and s.symbol_type == "function"), None)

        assert app_sym is not None, "App symbol should be indexed"
        assert button_sym is not None, "Button symbol should be indexed"

        call_dep = next((d for d in deps if d.caller_id == app_sym.id and d.callee_id == button_sym.id), None)
        assert call_dep is not None, "App -> Button call dependency should be resolved via @/components barrel"
        assert call_dep.dependency_type == "calls"

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_ts_class_inheritance_resolution(db_session, monkeypatch):
    """Test TS class inheritance and inherited method call resolution."""
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setattr("app.services.indexer_service.index_symbol_chunks", lambda **kwargs: None)

    temp_dir = tempfile.mkdtemp()
    try:
        root = Path(temp_dir)
        models_dir = root / "models"
        models_dir.mkdir(parents=True, exist_ok=True)

        # 1. Animal.ts
        animal_code = """
        export class Animal {
            eat(): string {
                return "eating";
            }
        }
        """
        (models_dir / "Animal.ts").write_text(animal_code, encoding="utf-8")

        # 2. Dog.ts extends Animal and calls this.eat()
        dog_code = """
        import { Animal } from './Animal';

        export class Dog extends Animal {
            barkAndEat(): string {
                return this.eat();
            }
        }
        """
        (models_dir / "Dog.ts").write_text(dog_code, encoding="utf-8")

        # Initialize git repo locally
        git_repo = git.Repo.init(str(root))
        git_repo.git.add(A=True)
        git_repo.index.commit("Initial commit")

        repo = Repository(
            id=str(uuid.uuid4()),
            name="test-ts-inheritance",
            url=str(root),
            local_path=str(root),
            status="pending",
        )
        db_session.add(repo)
        db_session.commit()

        success = indexer_service.index_repository(repo.id, db=db_session)
        assert success is True

        deps = db_session.query(Dependency).filter_by(repository_id=repo.id).all()
        symbols = {s.id: s for s in db_session.query(CodeSymbol).filter_by(repository_id=repo.id).all()}

        animal_cls = next((s for s in symbols.values() if s.symbol_name == "Animal" and s.symbol_type == "class"), None)
        dog_cls = next((s for s in symbols.values() if s.symbol_name == "Dog" and s.symbol_type == "class"), None)
        bark_method = next((s for s in symbols.values() if s.symbol_name == "barkAndEat"), None)
        eat_method = next((s for s in symbols.values() if s.symbol_name == "eat"), None)

        assert animal_cls is not None
        assert dog_cls is not None
        assert bark_method is not None
        assert eat_method is not None

        # Verify Dog inherits Animal
        inherits_dep = next((d for d in deps if d.caller_id == dog_cls.id and d.callee_id == animal_cls.id), None)
        assert inherits_dep is not None, "Dog should inherit Animal"
        assert inherits_dep.dependency_type == "inherits"

        # Verify barkAndEat calls Animal.eat
        call_dep = next((d for d in deps if d.caller_id == bark_method.id and d.callee_id == eat_method.id), None)
        assert call_dep is not None, "barkAndEat should resolve call to inherited eat method"

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_go_same_package_and_receiver_resolution(db_session, monkeypatch):
    """Test Go same-package directory symbol resolution and receiver method calls."""
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setattr("app.services.indexer_service.index_symbol_chunks", lambda **kwargs: None)

    temp_dir = tempfile.mkdtemp()
    try:
        root = Path(temp_dir)
        pkg_dir = root / "pkg" / "server"
        pkg_dir.mkdir(parents=True, exist_ok=True)

        # 1. server.go: defines Server struct and Start method calling s.Run() and logConfig()
        server_code = """package server

type Server struct {}

func (s *Server) Start() {
    s.Run()
    logConfig()
}
"""
        (pkg_dir / "server.go").write_text(server_code, encoding="utf-8")

        # 2. config.go: sibling file in same package defining logConfig() and (s *Server) Run()
        config_code = """package server

func logConfig() {}

func (s *Server) Run() {}
"""
        (pkg_dir / "config.go").write_text(config_code, encoding="utf-8")

        # Git init
        git_repo = git.Repo.init(str(root))
        git_repo.git.add(A=True)
        git_repo.index.commit("Initial Go commit")

        repo = Repository(
            id=str(uuid.uuid4()),
            name="test-go-pkg",
            url=str(root),
            local_path=str(root),
            language="go",
            status="pending",
        )
        db_session.add(repo)
        db_session.commit()

        success = indexer_service.index_repository(repo.id, db=db_session)
        assert success is True

        deps = db_session.query(Dependency).filter_by(repository_id=repo.id).all()
        symbols = {s.id: s for s in db_session.query(CodeSymbol).filter_by(repository_id=repo.id).all()}

        start_sym = next((s for s in symbols.values() if s.symbol_name == "Start"), None)
        run_sym = next((s for s in symbols.values() if s.symbol_name == "Run"), None)
        log_sym = next((s for s in symbols.values() if s.symbol_name == "logConfig"), None)

        assert start_sym is not None, "Start method should be indexed"
        assert run_sym is not None, "Run method should be indexed"
        assert log_sym is not None, "logConfig function should be indexed"

        # Verify Start calls s.Run() in sibling file
        run_call = next((d for d in deps if d.caller_id == start_sym.id and d.callee_id == run_sym.id), None)
        assert run_call is not None, "Start should resolve receiver call to s.Run in same package"

        # Verify Start calls logConfig() in sibling file without import
        log_call = next((d for d in deps if d.caller_id == start_sym.id and d.callee_id == log_sym.id), None)
        assert log_call is not None, "Start should resolve call to logConfig in same package"

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_java_same_package_and_wildcard_imports(db_session, monkeypatch):
    """Test Java same-package resolution and wildcard package imports."""
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setattr("app.services.indexer_service.index_symbol_chunks", lambda **kwargs: None)

    temp_dir = tempfile.mkdtemp()
    try:
        root = Path(temp_dir)
        service_dir = root / "src" / "service"
        model_dir = root / "src" / "model"
        service_dir.mkdir(parents=True, exist_ok=True)
        model_dir.mkdir(parents=True, exist_ok=True)

        # 1. OrderService.java in package com.example.service
        # uses PaymentHelper without import (same package) and Item via wildcard import
        order_svc_code = """package com.example.service;

import com.example.model.*;

public class OrderService {
    public void processOrder() {
        PaymentHelper.pay();
        Item.create();
    }
}
"""
        (service_dir / "OrderService.java").write_text(order_svc_code, encoding="utf-8")

        # 2. PaymentHelper.java in package com.example.service
        payment_helper_code = """package com.example.service;

public class PaymentHelper {
    public static void pay() {}
}
"""
        (service_dir / "PaymentHelper.java").write_text(payment_helper_code, encoding="utf-8")

        # 3. Item.java in package com.example.model
        item_code = """package com.example.model;

public class Item {
    public static void create() {}
}
"""
        (model_dir / "Item.java").write_text(item_code, encoding="utf-8")

        # Git init
        git_repo = git.Repo.init(str(root))
        git_repo.git.add(A=True)
        git_repo.index.commit("Initial Java commit")

        repo = Repository(
            id=str(uuid.uuid4()),
            name="test-java-pkg",
            url=str(root),
            local_path=str(root),
            language="java",
            status="pending",
        )
        db_session.add(repo)
        db_session.commit()

        success = indexer_service.index_repository(repo.id, db=db_session)
        assert success is True

        deps = db_session.query(Dependency).filter_by(repository_id=repo.id).all()
        symbols = {s.id: s for s in db_session.query(CodeSymbol).filter_by(repository_id=repo.id).all()}

        process_sym = next((s for s in symbols.values() if s.symbol_name == "processOrder"), None)
        pay_sym = next((s for s in symbols.values() if s.symbol_name == "pay"), None)
        create_sym = next((s for s in symbols.values() if s.symbol_name == "create"), None)

        assert process_sym is not None
        assert pay_sym is not None
        assert create_sym is not None

        # Verify same-package call: OrderService.processOrder -> PaymentHelper.pay
        pay_call = next((d for d in deps if d.caller_id == process_sym.id and d.callee_id == pay_sym.id), None)
        assert pay_call is not None, "OrderService should resolve call to PaymentHelper.pay in same package"

        # Verify wildcard import call: OrderService.processOrder -> Item.create
        create_call = next((d for d in deps if d.caller_id == process_sym.id and d.callee_id == create_sym.id), None)
        assert create_call is not None, "OrderService should resolve call to Item.create via wildcard import"

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_python_stdlib_filtering_no_phantom_edges(db_session, monkeypatch):
    """Test Python stdlib & builtins filtering to ensure no phantom heuristic edges."""
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setattr("app.services.indexer_service.index_symbol_chunks", lambda **kwargs: None)

    temp_dir = tempfile.mkdtemp()
    try:
        root = Path(temp_dir)

        # 1. utils.py defines custom 'dumps' function
        utils_code = """
def dumps(obj):
    return str(obj)
"""
        (root / "utils.py").write_text(utils_code, encoding="utf-8")

        # 2. worker.py calls json.dumps and len()
        worker_code = """
import json

def process_data(data):
    count = len(data)
    return json.dumps(data)
"""
        (root / "worker.py").write_text(worker_code, encoding="utf-8")

        # Git init
        git_repo = git.Repo.init(str(root))
        git_repo.git.add(A=True)
        git_repo.index.commit("Initial Python commit")

        repo = Repository(
            id=str(uuid.uuid4()),
            name="test-py-filter",
            url=str(root),
            local_path=str(root),
            language="python",
            status="pending",
        )
        db_session.add(repo)
        db_session.commit()

        success = indexer_service.index_repository(repo.id, db=db_session)
        assert success is True

        deps = db_session.query(Dependency).filter_by(repository_id=repo.id).all()
        symbols = {s.id: s for s in db_session.query(CodeSymbol).filter_by(repository_id=repo.id).all()}

        process_sym = next((s for s in symbols.values() if s.symbol_name == "process_data"), None)
        dumps_sym = next((s for s in symbols.values() if s.symbol_name == "dumps" and s.file_path == "utils.py"), None)

        assert process_sym is not None
        assert dumps_sym is not None

        # Verify process_data does NOT have a call dependency to utils.dumps
        phantom_dep = next((d for d in deps if d.caller_id == process_sym.id and d.callee_id == dumps_sym.id), None)
        assert phantom_dep is None, "process_data calling json.dumps should NOT create a phantom edge to utils.dumps"

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
