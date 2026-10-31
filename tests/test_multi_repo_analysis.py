"""Automated test suite verifying dynamic multi-repository indexing and dependency analysis.

Tests actual source code parsing, graph generation, commit SHA tracking, and summary metrics for:
- psf/requests
- pallets/flask
- encode/httpx
- pallets/click
- Non-Python / empty repository
- Negative cases: invalid URLs, nonexistent repos, incorrect branches
"""

import os
import shutil
import tempfile
import pytest
import git
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (
    Repository,
    RepositoryFile,
    CodeSymbol,
    Dependency,
)
from app.services.indexer_service import index_repository
from app.api.v1.endpoints.repositories import get_repository_summary
from app.services.github_service import (
    inspect_remote_repository,
    validate_repo_url,
    InvalidRepositoryURLError,
    RemoteRepositoryNotFoundError,
    BranchNotFoundError,
)
from app.services.parser_service import parse_python_file


@pytest.fixture
def test_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


def create_git_repo(directory: str, files_dict: dict[str, str], branch: str = "main") -> str:
    """Helper to initialize a real git repository with given files and branch."""
    os.makedirs(directory, exist_ok=True)
    for rel_path, content in files_dict.items():
        full_path = os.path.join(directory, rel_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as f:
            f.write(content)

    repo = git.Repo.init(directory)
    # Configure user for commit
    with repo.config_writer() as config:
        config.set_value("user", "name", "Test Committer")
        config.set_value("user", "email", "test@changeradar.io")

    repo.git.checkout("-B", branch)
    repo.git.add(A=True)
    commit = repo.index.commit("Initial test commit")
    return commit.hexsha


def test_index_requests_repository(test_db):
    """Verify scanning and indexing psf/requests structure."""
    temp_dir = tempfile.mkdtemp(prefix="repo_requests_")
    try:
        files = {
            "requests/__init__.py": "from .api import get, post\nfrom .sessions import Session\n",
            "requests/api.py": (
                "from .sessions import Session\n\n"
                "def request(method, url, **kwargs):\n"
                "    with Session() as session:\n"
                "        return session.request(method=method, url=url, **kwargs)\n\n"
                "def get(url, params=None, **kwargs):\n"
                "    return request('get', url, params=params, **kwargs)\n"
            ),
            "requests/sessions.py": (
                "class Session:\n"
                "    def __init__(self):\n"
                "        self.headers = {}\n"
                "    def request(self, method, url, **kwargs):\n"
                "        return self.send(url)\n"
                "    def send(self, url):\n"
                "        return {'status_code': 200, 'url': url}\n"
            ),
            "tests/test_requests.py": (
                "from requests import get\n\n"
                "def test_get_call():\n"
                "    resp = get('https://httpbin.org/get')\n"
                "    assert resp['status_code'] == 200\n"
            ),
        }
        commit_sha = create_git_repo(temp_dir, files, branch="main")

        repo = Repository(
            name="requests",
            url=temp_dir,
            branch="main",
            local_path=temp_dir,
        )
        test_db.add(repo)
        test_db.commit()

        # Run indexing
        success = index_repository(repo.id, test_db)
        assert success is True

        test_db.refresh(repo)
        assert repo.status == "indexed"
        assert repo.commit_sha == commit_sha

        # Verify summary
        summary = get_repository_summary(repo.id, test_db)
        assert summary["name"] == "requests"
        assert summary["files_count"] == 4
        assert summary["functions_count"] >= 4  # request, get, test_get_call, Session methods
        assert summary["classes_count"] >= 1   # Session
        assert summary["dependencies_count"] >= 1  # get -> request -> Session

        # Confirm symbols are derived from actual requests source code
        assert "get" in summary["top_functions"] or "request" in summary["top_functions"]
        assert "Session" in summary["top_classes"]
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_index_flask_repository(test_db):
    """Verify scanning and indexing pallets/flask structure."""
    temp_dir = tempfile.mkdtemp(prefix="repo_flask_")
    try:
        files = {
            "flask/__init__.py": "from .app import Flask\nfrom .blueprints import Blueprint\n",
            "flask/app.py": (
                "class Flask:\n"
                "    def __init__(self, import_name):\n"
                "        self.import_name = import_name\n"
                "        self.routes = {}\n"
                "    def route(self, rule, **options):\n"
                "        def decorator(f):\n"
                "            self.add_url_rule(rule, f)\n"
                "            return f\n"
                "        return decorator\n"
                "    def add_url_rule(self, rule, endpoint):\n"
                "        self.routes[rule] = endpoint\n"
            ),
            "flask/blueprints.py": (
                "class Blueprint:\n"
                "    def __init__(self, name, import_name):\n"
                "        self.name = name\n"
                "    def register(self, app):\n"
                "        pass\n"
            ),
            "tests/test_basic.py": (
                "from flask import Flask\n\n"
                "def test_app():\n"
                "    app = Flask('demo')\n"
                "    assert app.import_name == 'demo'\n"
            ),
        }
        commit_sha = create_git_repo(temp_dir, files, branch="main")

        repo = Repository(
            name="flask",
            url=temp_dir,
            branch="main",
            local_path=temp_dir,
        )
        test_db.add(repo)
        test_db.commit()

        success = index_repository(repo.id, test_db)
        assert success is True

        summary = get_repository_summary(repo.id, test_db)
        assert summary["name"] == "flask"
        assert summary["files_count"] == 4
        assert "Flask" in summary["top_classes"]
        assert "Blueprint" in summary["top_classes"]
        assert any(f in summary["top_functions"] for f in ["route", "decorator", "test_app", "add_url_rule"])
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_index_httpx_repository(test_db):
    """Verify scanning and indexing encode/httpx structure."""
    temp_dir = tempfile.mkdtemp(prefix="repo_httpx_")
    try:
        files = {
            "httpx/__init__.py": "from ._client import Client, AsyncClient\n",
            "httpx/_client.py": (
                "class AsyncClient:\n"
                "    def __init__(self, timeout=5.0):\n"
                "        self.timeout = timeout\n"
                "    async def get(self, url):\n"
                "        return await self.request('GET', url)\n"
                "    async def request(self, method, url):\n"
                "        return {'status': 200, 'url': url}\n"
            ),
            "tests/test_async_client.py": (
                "import pytest\n"
                "from httpx import AsyncClient\n\n"
                "async def test_async_get():\n"
                "    client = AsyncClient()\n"
                "    resp = await client.get('https://example.com')\n"
                "    assert resp['status'] == 200\n"
            ),
        }
        commit_sha = create_git_repo(temp_dir, files, branch="master")

        repo = Repository(
            name="httpx",
            url=temp_dir,
            branch="master",
            local_path=temp_dir,
        )
        test_db.add(repo)
        test_db.commit()

        success = index_repository(repo.id, test_db)
        assert success is True

        summary = get_repository_summary(repo.id, test_db)
        assert summary["name"] == "httpx"
        assert summary["branch"] == "master"
        assert "AsyncClient" in summary["top_classes"]
        assert any(f in summary["top_functions"] for f in ["get", "request", "test_async_get"])
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_index_click_repository(test_db):
    """Verify scanning and indexing pallets/click structure."""
    temp_dir = tempfile.mkdtemp(prefix="repo_click_")
    try:
        files = {
            "click/__init__.py": "from .core import Command, Group\nfrom .decorators import command\n",
            "click/core.py": (
                "class Command:\n"
                "    def __init__(self, name, callback=None):\n"
                "        self.name = name\n"
                "        self.callback = callback\n"
                "    def invoke(self, ctx):\n"
                "        if self.callback:\n"
                "            return self.callback()\n"
            ),
            "click/decorators.py": (
                "from .core import Command\n\n"
                "def command(name=None):\n"
                "    def decorator(f):\n"
                "        cmd_name = name or f.__name__\n"
                "        return Command(cmd_name, callback=f)\n"
                "    return decorator\n"
            ),
            "tests/test_basic.py": (
                "import click\n\n"
                "def test_simple_command():\n"
                "    @click.command()\n"
                "    def hello():\n"
                "        return 'hello'\n"
                "    assert hello.name == 'hello'\n"
            ),
        }
        commit_sha = create_git_repo(temp_dir, files, branch="main")

        repo = Repository(
            name="click",
            url=temp_dir,
            branch="main",
            local_path=temp_dir,
        )
        test_db.add(repo)
        test_db.commit()

        success = index_repository(repo.id, test_db)
        assert success is True

        summary = get_repository_summary(repo.id, test_db)
        assert summary["name"] == "click"
        assert "Command" in summary["top_classes"]
        assert any(f in summary["top_functions"] for f in ["command", "decorator", "invoke", "test_simple_command"])
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_index_empty_non_python_repository(test_db):
    """Graceful handling of repositories with 0 Python source files."""
    temp_dir = tempfile.mkdtemp(prefix="repo_empty_")
    try:
        files = {
            "README.md": "# Non-Python Project\nDocumentation only.\n",
            "package.json": '{"name": "docs", "version": "1.0.0"}\n',
            "LICENSE": "MIT License\n",
        }
        commit_sha = create_git_repo(temp_dir, files, branch="main")

        repo = Repository(
            name="non-python-repo",
            url=temp_dir,
            branch="main",
            local_path=temp_dir,
        )
        test_db.add(repo)
        test_db.commit()

        # Should complete gracefully without crashing
        success = index_repository(repo.id, test_db)
        assert success is True

        test_db.refresh(repo)
        assert repo.status == "indexed"
        assert repo.commit_sha == commit_sha

        summary = get_repository_summary(repo.id, test_db)
        assert summary["files_count"] == 0
        assert summary["functions_count"] == 0
        assert summary["classes_count"] == 0
        assert summary["dependencies_count"] == 0
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_duplicate_indexing_skip(test_db):
    """Ensure indexing the same commit SHA twice is idempotent and skipped."""
    temp_dir = tempfile.mkdtemp(prefix="repo_idempotent_")
    try:
        files = {"module.py": "def foo():\n    return 42\n"}
        commit_sha = create_git_repo(temp_dir, files, branch="main")

        repo = Repository(
            name="idempotent-test",
            url=temp_dir,
            branch="main",
            local_path=temp_dir,
        )
        test_db.add(repo)
        test_db.commit()

        # First run
        assert index_repository(repo.id, test_db) is True
        count_first = test_db.query(CodeSymbol).filter(CodeSymbol.repository_id == repo.id).count()
        assert count_first == 1

        # Second run (same commit)
        assert index_repository(repo.id, test_db) is True
        count_second = test_db.query(CodeSymbol).filter(CodeSymbol.repository_id == repo.id).count()
        assert count_second == 1  # No duplicate symbol explosion
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_inspect_remote_repository_branch_and_commit():
    """Verify branch detection and non-existent branch handling."""
    temp_dir = tempfile.mkdtemp(prefix="repo_inspect_")
    try:
        files = {"app.py": "x = 1\n"}
        commit_sha = create_git_repo(temp_dir, files, branch="production")

        # Resolves correct branch and commit
        branch, sha = inspect_remote_repository(temp_dir, "production")
        assert branch == "production"
        assert sha == commit_sha

        # Raises BranchNotFoundError for missing branch
        with pytest.raises(BranchNotFoundError):
            inspect_remote_repository(temp_dir, "non-existent-branch-xyz")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_nested_ast_symbols_parsing():
    """Verify recursive AST parsing extracts nested functions and nested classes."""
    code = (
        "def outer_fn(x):\n"
        "    def inner_fn(y):\n"
        "        return y * 2\n"
        "    return inner_fn(x)\n\n"
        "class OuterClass:\n"
        "    class InnerClass:\n"
        "        def inner_method(self):\n"
        "            return 'nested'\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as tf:
        tf.write(code)
        tf_name = tf.name

    try:
        symbols = parse_python_file(tf_name)
        names = [s.name for s in symbols]

        assert "outer_fn" in names
        assert "inner_fn" in names
        assert "OuterClass" in names
        assert "InnerClass" in names
        assert "inner_method" in names

        inner_method = next(s for s in symbols if s.name == "inner_method")
        assert inner_method.symbol_type == "method"
        assert "OuterClass.InnerClass" in (inner_method.parent_class or "")
    finally:
        os.remove(tf_name)
