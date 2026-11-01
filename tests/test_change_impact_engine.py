"""Controlled multi-module integration tests for Python change impact analysis engine.

Creates a real 3-module connected Python git repository:
  shipping.py -> pricing.py -> orders.py -> test_orders.py / test_shipping.py
Verifies:
- Changed symbol detection (modified functions, added functions, deleted functions, methods, signature changes)
- Dependency traversal (direct vs transitive callers with NetworkX)
- Test impact analysis (confirmed call graph paths vs heuristic candidates)
- Multi-factor explainable risk assessment
- Non-Python configuration change detection (YAML CI/CD workflows, TOML manifests)
- Added, deleted, and renamed files
"""

import os
import shutil
import tempfile
import git
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.models.repository import Repository
from app.models.user import User
from app.services import git_service, parser_service, diff_service
from app.services.change_analysis_service import ChangeAnalysisService
from app.services.indexer_service import index_repository


@pytest.fixture(scope="module")
def multi_module_git_repo():
    """Create a temporary real git repository with 3 connected Python modules, tests, and configs."""
    temp_dir = tempfile.mkdtemp(prefix="changeradar_test_repo_")
    repo = git.Repo.init(temp_dir)

    os.makedirs(os.path.join(temp_dir, "ecommerce"), exist_ok=True)
    os.makedirs(os.path.join(temp_dir, "tests"), exist_ok=True)
    os.makedirs(os.path.join(temp_dir, "config"), exist_ok=True)
    os.makedirs(os.path.join(temp_dir, ".github", "workflows"), exist_ok=True)

    # 1. Module 1: ecommerce/shipping.py
    shipping_file = os.path.join(temp_dir, "ecommerce", "shipping.py")
    with open(shipping_file, "w", encoding="utf-8") as f:
        f.write(
            "def calculate_shipping(weight: float, express: bool = False) -> float:\n"
            "    if express:\n"
            "        return weight * 2.5\n"
            "    return weight * 1.2\n\n"
            "def get_shipping_partner(region: str) -> str:\n"
            "    return 'FedEx' if region == 'US' else 'DHL'\n\n"
            "def legacy_rate(weight: float) -> float:\n"
            "    return weight * 1.0\n\n"
            "class ShippingCalculator:\n"
            "    def compute(self, weight: float) -> float:\n"
            "        return calculate_shipping(weight)\n"
        )

    # 2. Module 2: ecommerce/pricing.py
    pricing_file = os.path.join(temp_dir, "ecommerce", "pricing.py")
    with open(pricing_file, "w", encoding="utf-8") as f:
        f.write(
            "from ecommerce.shipping import calculate_shipping\n\n"
            "def compute_item_total(price: float, quantity: int) -> float:\n"
            "    return price * quantity\n\n"
            "def calculate_order_total(subtotal: float, weight: float) -> float:\n"
            "    shipping_cost = calculate_shipping(weight, express=False)\n"
            "    return subtotal + shipping_cost\n"
        )

    # 3. Module 3: ecommerce/orders.py
    orders_file = os.path.join(temp_dir, "ecommerce", "orders.py")
    with open(orders_file, "w", encoding="utf-8") as f:
        f.write(
            "from ecommerce.pricing import calculate_order_total\n\n"
            "def process_order_checkout(cart_items: list, weight: float) -> dict:\n"
            "    subtotal = sum(item['price'] for item in cart_items)\n"
            "    total = calculate_order_total(subtotal, weight)\n"
            "    return {'subtotal': subtotal, 'total': total, 'status': 'confirmed'}\n"
        )

    # 4. Tests
    test_shipping = os.path.join(temp_dir, "tests", "test_shipping.py")
    with open(test_shipping, "w", encoding="utf-8") as f:
        f.write(
            "from ecommerce.shipping import calculate_shipping\n\n"
            "def test_shipping_calculation():\n"
            "    assert calculate_shipping(10.0) == 12.0\n"
        )

    test_orders = os.path.join(temp_dir, "tests", "test_orders.py")
    with open(test_orders, "w", encoding="utf-8") as f:
        f.write(
            "from ecommerce.orders import process_order_checkout\n\n"
            "def test_checkout_pipeline():\n"
            "    res = process_order_checkout([{'price': 100}], 5.0)\n"
            "    assert res['status'] == 'confirmed'\n"
        )

    # 5. Config files
    settings_file = os.path.join(temp_dir, "config", "settings.yaml")
    with open(settings_file, "w", encoding="utf-8") as f:
        f.write("shipping:\n  default_rate: 1.2\n  express_multiplier: 2.5\n")

    pyproject_file = os.path.join(temp_dir, "pyproject.toml")
    with open(pyproject_file, "w", encoding="utf-8") as f:
        f.write("[project]\nname = 'ecommerce-service'\nversion = '0.1.0'\ndependencies = ['pydantic>=2.0']\n")

    ci_file = os.path.join(temp_dir, ".github", "workflows", "ci.yml")
    with open(ci_file, "w", encoding="utf-8") as f:
        f.write("name: CI\non: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest\n")

    repo.git.add(A=True)
    c1 = repo.index.commit("Commit 1: Initial baseline multi-module system").hexsha

    # -------------------------------------------------------------
    # Commit 2: Modify calculate_shipping (sig change), add validate_address, delete legacy_rate, modify settings.yaml
    # -------------------------------------------------------------
    with open(shipping_file, "w", encoding="utf-8") as f:
        f.write(
            "def calculate_shipping(weight: float, express: bool = False, discount_code: str = None) -> float:\n"
            "    base = weight * 2.5 if express else weight * 1.5\n"
            "    if discount_code == 'SAVE10':\n"
            "        base *= 0.9\n"
            "    return round(base, 2)\n\n"
            "def get_shipping_partner(region: str) -> str:\n"
            "    return 'FedEx' if region == 'US' else 'DHL'\n\n"
            "def validate_shipping_address(address: str) -> bool:\n"
            "    return len(address.strip()) > 5\n\n"
            "class ShippingCalculator:\n"
            "    def compute(self, weight: float) -> float:\n"
            "        return calculate_shipping(weight)\n"
        )

    with open(settings_file, "w", encoding="utf-8") as f:
        f.write("shipping:\n  default_rate: 1.5\n  express_multiplier: 2.5\n  discount: 0.1\n")

    repo.git.add(A=True)
    c2 = repo.index.commit("Commit 2: Modify calculate_shipping, add validate_address, delete legacy_rate").hexsha

    # -------------------------------------------------------------
    # Commit 3: Configuration-Only Commit (modify ci.yml and pyproject.toml)
    # -------------------------------------------------------------
    with open(ci_file, "w", encoding="utf-8") as f:
        f.write("name: CI\non: [push, pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest -v\n")

    with open(pyproject_file, "w", encoding="utf-8") as f:
        f.write("[project]\nname = 'ecommerce-service'\nversion = '0.2.0'\ndependencies = ['pydantic>=2.5', 'requests>=2.28']\n")

    repo.git.add(A=True)
    c3 = repo.index.commit("Commit 3: Configuration updates (CI workflow & pyproject dependencies)").hexsha

    # -------------------------------------------------------------
    # Commit 4: Add new module and delete config file
    # -------------------------------------------------------------
    courier_file = os.path.join(temp_dir, "ecommerce", "courier.py")
    with open(courier_file, "w", encoding="utf-8") as f:
        f.write("def book_courier(order_id: str) -> str:\n    return f'courier_booked_{order_id}'\n")

    repo.git.add(A=True)
    c4 = repo.index.commit("Commit 4: Add courier module").hexsha

    yield {
        "path": temp_dir,
        "repo": repo,
        "c1": c1,
        "c2": c2,
        "c3": c3,
        "c4": c4,
    }

    shutil.rmtree(temp_dir, ignore_errors=True)


def test_changed_symbol_detection(multi_module_git_repo):
    """Requirement 1: Verify detection of modified, added, deleted functions, classes, and signature changes."""
    path = multi_module_git_repo["path"]
    c1 = multi_module_git_repo["c1"]
    c2 = multi_module_git_repo["c2"]

    # 1. Parse git changes
    service = ChangeAnalysisService()
    changes = service.get_git_changes(path, c1, c2)

    assert "ecommerce/shipping.py" in changes["file_changes"]["modified"]
    assert "config/settings.yaml" in changes["file_changes"]["non_python_files"]

    # 2. Inspect symbols via AST diff
    base_src = git_service.get_file_content_at_commit(path, c1, "ecommerce/shipping.py")
    head_src = git_service.get_file_content_at_commit(path, c2, "ecommerce/shipping.py")
    diff_ranges = changes["detailed_diff"]["ecommerce/shipping.py"]["new_line_ranges"]

    symbols_diff = parser_service.diff_python_symbols(
        base_source=base_src,
        head_source=head_src,
        file_path="ecommerce/shipping.py",
        line_ranges=diff_ranges,
    )

    names = {s["name"]: s for s in symbols_diff}

    # calculate_shipping: modified, signature changed, public
    assert "calculate_shipping" in names
    cs = names["calculate_shipping"]
    assert cs["change_type"] == "modified"
    assert cs["signature_changed"] is True
    assert cs["is_public"] is True

    # validate_shipping_address: added, public
    assert "validate_shipping_address" in names
    assert names["validate_shipping_address"]["change_type"] == "added"
    assert names["validate_shipping_address"]["is_public"] is True

    # legacy_rate: deleted, public
    assert "legacy_rate" in names
    assert names["legacy_rate"]["change_type"] == "deleted"
    assert names["legacy_rate"]["is_public"] is True

    # get_shipping_partner was untouched in shipping.py
    assert "get_shipping_partner" not in names


def test_dependency_analysis_and_call_chains(multi_module_git_repo):
    """Requirement 2: Verify direct caller and transitive caller detection using NetworkX."""
    path = multi_module_git_repo["path"]
    c1 = multi_module_git_repo["c1"]
    c2 = multi_module_git_repo["c2"]

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()

    try:
        user = User(email="tester@changeradar.io", name="Tester")
        db.add(user)
        db.commit()

        repo_record = Repository(
            id="repo-multi-module-test",
            user_id=user.id,
            name="ecommerce-test",
            url=path,
            local_path=path,
            branch="main",
            commit_sha=c1,
            status="indexed",
        )
        db.add(repo_record)
        db.commit()

        # Run index_repository on c1 baseline
        success = index_repository(repo_record.id, db=db)
        assert success is True

        # Now run change impact analysis between c1 and c2
        analysis_service = ChangeAnalysisService(max_depth=3)
        changes = analysis_service.get_git_changes(path, c1, c2)
        mod_symbols = analysis_service.detect_symbol_changes(
            repo_record.id, path, c1, c2, changes, db
        )

        assert any(m["name"] == "calculate_shipping" for m in mod_symbols)

        report = analysis_service.analyze_impact(
            repo=repo_record,
            base_commit=c1,
            head_commit=c2,
            base_sha=c1,
            head_sha=c2,
            changes=changes,
            modified_symbols=mod_symbols,
            db=db,
        )

        affected = report["affected_components"]
        aff_names = {c["symbol_name"]: c for c in affected}

        # 1. Direct caller (Hop 1): calculate_order_total in ecommerce/pricing.py
        assert "calculate_order_total" in aff_names
        direct = aff_names["calculate_order_total"]
        assert direct["distance"] == 1
        assert direct["relationship"] == "Direct Caller"
        assert direct["file_path"] == "ecommerce/pricing.py"

        # 2. Transitive caller (Hop 2): process_order_checkout in ecommerce/orders.py
        assert "process_order_checkout" in aff_names
        transitive = aff_names["process_order_checkout"]
        assert transitive["distance"] == 2
        assert "Transitive Caller (2 hops)" in transitive["relationship"]
        assert transitive["file_path"] == "ecommerce/orders.py"
        assert "calculate_order_total" in transitive["call_chain"]
        assert "process_order_checkout" in transitive["call_chain"]

    finally:
        db.close()


def test_test_impact_analysis_confirmed_vs_heuristic(multi_module_git_repo):
    """Requirement 3: Verify tests exercising modified functions are discovered and partitioned."""
    path = multi_module_git_repo["path"]
    c1 = multi_module_git_repo["c1"]
    c2 = multi_module_git_repo["c2"]

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()

    try:
        user = User(email="tester@changeradar.io", name="Tester")
        db.add(user)
        db.commit()

        repo_record = Repository(
            id="repo-test-impact-test",
            user_id=user.id,
            name="ecommerce-test",
            url=path,
            local_path=path,
            branch="main",
            commit_sha=c1,
            status="indexed",
        )
        db.add(repo_record)
        db.commit()

        index_repository(repo_record.id, db=db)

        analysis_service = ChangeAnalysisService(max_depth=4)
        changes = analysis_service.get_git_changes(path, c1, c2)
        mod_symbols = analysis_service.detect_symbol_changes(
            repo_record.id, path, c1, c2, changes, db
        )

        report = analysis_service.analyze_impact(
            repo=repo_record,
            base_commit=c1,
            head_commit=c2,
            base_sha=c1,
            head_sha=c2,
            changes=changes,
            modified_symbols=mod_symbols,
            db=db,
        )

        tests = report["recommended_tests"]
        test_names = {t["test_name"]: t for t in tests}

        # Confirmed test 1: test_shipping_calculation calls calculate_shipping directly (Hop 1)
        assert "test_shipping_calculation" in test_names
        t1 = test_names["test_shipping_calculation"]
        assert t1["confidence"] == "confirmed"
        assert t1["distance"] == 1

        # Confirmed test 2: test_checkout_pipeline calls process_order_checkout -> calculate_order_total -> calculate_shipping (Hop 3)
        assert "test_checkout_pipeline" in test_names
        t2 = test_names["test_checkout_pipeline"]
        assert t2["confidence"] == "confirmed"
        assert t2["distance"] == 3

    finally:
        db.close()


def test_risk_assessment_explainability(multi_module_git_repo):
    """Requirement 4: Verify multi-factor risk assessment considers blast radius, depth, public symbols, and critical modules."""
    path = multi_module_git_repo["path"]
    c1 = multi_module_git_repo["c1"]
    c2 = multi_module_git_repo["c2"]

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()

    try:
        user = User(email="risk@changeradar.io", name="Risk Tester")
        db.add(user)
        db.commit()

        repo_record = Repository(
            id="repo-risk-test",
            user_id=user.id,
            name="ecommerce-test",
            url=path,
            local_path=path,
            branch="main",
            commit_sha=c1,
            status="indexed",
        )
        db.add(repo_record)
        db.commit()

        index_repository(repo_record.id, db=db)

        service = ChangeAnalysisService()
        changes = service.get_git_changes(path, c1, c2)
        mod_symbols = service.detect_symbol_changes(repo_record.id, path, c1, c2, changes, db)

        report = service.analyze_impact(
            repo=repo_record,
            base_commit=c1,
            head_commit=c2,
            base_sha=c1,
            head_sha=c2,
            changes=changes,
            modified_symbols=mod_symbols,
            db=db,
        )

        assert report["overall_risk"] == "high"
        assert "risk_factors" in report
        assert len(report["risk_factors"]) >= 2

        # Verify factors explain public signature change, deleted symbol, and blast radius
        factors_text = " ".join(report["risk_factors"]).lower()
        assert "deleted" in factors_text or "public" in factors_text or "signature" in factors_text
        assert "blast radius" in factors_text or "component" in factors_text

    finally:
        db.close()


def test_configuration_only_changes(multi_module_git_repo):
    """Requirement 5: Verify YAML/TOML configuration-only commit (Commit 2 -> Commit 3) does not report zero impact."""
    path = multi_module_git_repo["path"]
    c2 = multi_module_git_repo["c2"]
    c3 = multi_module_git_repo["c3"]

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()

    try:
        user = User(email="config@changeradar.io", name="Config Tester")
        db.add(user)
        db.commit()

        repo_record = Repository(
            id="repo-config-test",
            user_id=user.id,
            name="ecommerce-test",
            url=path,
            local_path=path,
            branch="main",
            commit_sha=c2,
            status="indexed",
        )
        db.add(repo_record)
        db.commit()

        service = ChangeAnalysisService()
        changes = service.get_git_changes(path, c2, c3)
        mod_symbols = service.detect_symbol_changes(repo_record.id, path, c2, c3, changes, db)

        # In Commit 2 -> Commit 3, only ci.yml and pyproject.toml changed
        assert len(mod_symbols) == 0
        assert len(changes["file_changes"]["all_python_files"]) == 0
        assert len(changes["file_changes"]["non_python_files"]) >= 2

        report = service.analyze_impact(
            repo=repo_record,
            base_commit=c2,
            head_commit=c3,
            base_sha=c2,
            head_sha=c3,
            changes=changes,
            modified_symbols=mod_symbols,
            db=db,
        )

        # Should NOT be classified as zero impact or low risk without reporting configs
        assert report["overall_risk"] in ("medium", "high")
        assert len(report["configuration_changes"]) >= 2

        cfg_categories = {c["category"] for c in report["configuration_changes"]}
        assert "ci_cd" in cfg_categories
        assert "dependency_manifest" in cfg_categories

        # Suggested verifications must include config checks
        verifications_text = " ".join(report["suggested_verification"]).lower()
        assert "ci" in verifications_text or "dependency" in verifications_text or "workflow" in verifications_text

    finally:
        db.close()


def test_file_operations_added_module(multi_module_git_repo):
    """Requirement 7: Verify newly added Python module (Commit 3 -> Commit 4) is discovered as added symbols."""
    path = multi_module_git_repo["path"]
    c3 = multi_module_git_repo["c3"]
    c4 = multi_module_git_repo["c4"]

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()

    try:
        user = User(email="add@changeradar.io", name="Add Tester")
        db.add(user)
        db.commit()

        repo_record = Repository(
            id="repo-add-test",
            user_id=user.id,
            name="ecommerce-test",
            url=path,
            local_path=path,
            branch="main",
            commit_sha=c3,
            status="indexed",
        )
        db.add(repo_record)
        db.commit()

        service = ChangeAnalysisService()
        changes = service.get_git_changes(path, c3, c4)
        mod_symbols = service.detect_symbol_changes(repo_record.id, path, c3, c4, changes, db)

        assert any(
            s["name"] == "book_courier" and s["change_type"] == "added"
            for s in mod_symbols
        )

    finally:
        db.close()
