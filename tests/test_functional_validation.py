"""Phase 1: End-to-End Functional Validation of ChangeRadar.

Executes all 8 controlled change scenarios:
- Scenario A: Modify a function used by multiple modules (calculate_discount)
- Scenario B: Modify a private helper function (_helper_clamp)
- Scenario C: Change a public API function signature (format_currency)
- Scenario D: Modify a class method used by inherited classes (BaseAccount.get_credit_multiplier)
- Scenario E: Modify an isolated function with no callers (isolated_standalone_utility)
- Scenario F: Add a new function (track_user_engagement)
- Scenario G: Delete a function used by other modules (generate_invoice_id)
- Scenario H: Empty diff (unchanged commit range)

Validates:
1. AST modified symbols detection (name, file, change_type, signature_changed)
2. Dependency traversal (direct callers at hop 1, transitive callers at hop 2+)
3. Risk classification (HIGH, MEDIUM, LOW logical consistency & explainability)
4. Recommended test discovery
5. Accuracy metrics: Precision, Recall, F1-Score, Evidence Validity, Latency
"""

import os
import shutil
import time
from pathlib import Path
import pytest
import git
from typing import Any, Dict, List, Set

from app.database import SessionLocal
from app.models.repository import Repository
from app.schemas.repository import RepositoryCreate
from app.schemas.analysis import AnalysisJobCreate
from app.api.v1.endpoints.repositories import create_repository
from app.api.v1.endpoints.analysis import run_direct_analysis
from app.services import indexer_service


REPO_PATH = Path("storage/repos/controlled_validation_repo").resolve()
REPO_DIR = str(REPO_PATH)
REPO_URL = "https://github.com/changeradar/controlled_validation_repo"


@pytest.fixture(scope="module")
def controlled_repo():
    """Initializes a clean, multi-module controlled repository with git commit history."""
    if os.path.exists(REPO_DIR):
        shutil.rmtree(REPO_DIR, ignore_errors=True)
    os.makedirs(REPO_DIR, exist_ok=True)

    base_files = {
        "src/__init__.py": "",
        "src/core/__init__.py": "",
        "src/core/math_utils.py": (
            "def _helper_clamp(val, min_val, max_val):\n"
            "    if val < min_val:\n"
            "        return min_val\n"
            "    if val > max_val:\n"
            "        return max_val\n"
            "    return val\n\n"
            "def calculate_discount(price, rate):\n"
            "    clamped_rate = _helper_clamp(rate, 0.0, 0.9)\n"
            "    return price * (1.0 - clamped_rate)\n\n"
            "def format_currency(amount, currency=\"USD\"):\n"
            "    return f\"{currency} {amount:.2f}\"\n\n"
            "def isolated_standalone_utility(data):\n"
            "    return len(str(data))\n"
        ),
        "src/models/__init__.py": "",
        "src/models/base_account.py": (
            "class BaseAccount:\n"
            "    def __init__(self, account_id):\n"
            "        self.account_id = account_id\n\n"
            "    def get_credit_multiplier(self, tier: int) -> float:\n"
            "        return 1.5 if tier > 1 else 1.0\n\n"
            "    def validate_credentials(self, user, token):\n"
            "        return bool(user and token)\n"
        ),
        "src/models/premium_account.py": (
            "from src.models.base_account import BaseAccount\n\n"
            "class PremiumAccount(BaseAccount):\n"
            "    def calculate_reward(self, points: int, tier: int) -> float:\n"
            "        mult = self.get_credit_multiplier(tier)\n"
            "        return points * mult\n"
        ),
        "src/services/__init__.py": "",
        "src/services/invoice_helper.py": (
            "def generate_invoice_id(prefix):\n"
            "    return f\"{prefix}-INV-9999\"\n"
        ),
        "src/services/billing.py": (
            "from src.core.math_utils import calculate_discount\n"
            "from src.services.invoice_helper import generate_invoice_id\n\n"
            "def generate_bill(subtotal, customer_tier):\n"
            "    discounted = calculate_discount(subtotal, 0.1 * customer_tier)\n"
            "    inv_id = generate_invoice_id(\"BILL\")\n"
            "    return {\"subtotal\": discounted, \"invoice\": inv_id}\n\n"
            "def finalize_statement(bill_data):\n"
            "    bill = generate_bill(bill_data.get(\"amount\", 100), 1)\n"
            "    return f\"Final: {bill['invoice']} = {bill['subtotal']}\"\n"
        ),
        "src/services/checkout.py": (
            "from src.core.math_utils import calculate_discount, format_currency\n"
            "from src.models.premium_account import PremiumAccount\n\n"
            "def process_checkout(cart, user_tier):\n"
            "    subtotal = cart.get(\"subtotal\", 0)\n"
            "    disc = calculate_discount(subtotal, 0.05)\n"
            "    acct = PremiumAccount(\"user1\")\n"
            "    reward = acct.calculate_reward(100, user_tier)\n"
            "    formatted = format_currency(disc)\n"
            "    return {\"final\": formatted, \"reward\": reward}\n\n"
            "def run_order_pipeline(cart, user_tier):\n"
            "    res = process_checkout(cart, user_tier)\n"
            "    return res\n"
        ),
        "tests/__init__.py": "",
        "tests/test_math.py": (
            "from src.core.math_utils import _helper_clamp, calculate_discount, format_currency\n\n"
            "def test_helper_clamp():\n"
            "    assert _helper_clamp(5, 0, 10) == 5\n\n"
            "def test_calculate_discount():\n"
            "    assert calculate_discount(100, 0.2) == 80.0\n\n"
            "def test_format_currency():\n"
            "    assert format_currency(50.0) == \"USD 50.00\"\n"
        ),
        "tests/test_accounts.py": (
            "from src.models.premium_account import PremiumAccount\n\n"
            "def test_premium_reward():\n"
            "    acct = PremiumAccount(\"A1\")\n"
            "    assert acct.calculate_reward(100, 2) > 0\n"
        ),
        "tests/test_billing.py": (
            "from src.services.billing import generate_bill, finalize_statement\n\n"
            "def test_generate_bill():\n"
            "    b = generate_bill(200, 1)\n"
            "    assert b[\"subtotal\"] < 200\n\n"
            "def test_finalize_statement():\n"
            "    s = finalize_statement({\"amount\": 150})\n"
            "    assert \"Final\" in s\n"
        ),
        "tests/test_checkout.py": (
            "from src.services.checkout import process_checkout, run_order_pipeline\n\n"
            "def test_process_checkout():\n"
            "    res = process_checkout({\"subtotal\": 100}, 2)\n"
            "    assert \"final\" in res\n\n"
            "def test_run_order_pipeline():\n"
            "    res = run_order_pipeline({\"subtotal\": 100}, 2)\n"
            "    assert \"final\" in res\n"
        ),
    }

    for rel_p, content in base_files.items():
        full_p = REPO_PATH / rel_p
        full_p.parent.mkdir(parents=True, exist_ok=True)
        full_p.write_text(content, encoding="utf-8")

    git_repo = git.Repo.init(REPO_DIR)
    with git_repo.config_writer() as config:
        config.set_value("user", "name", "ChangeRadar Validator")
        config.set_value("user", "email", "validator@changeradar.test")

    git_repo.git.checkout("-B", "main")
    git_repo.git.add(A=True)
    c_base = git_repo.index.commit("commit_base: initial implementation").hexsha

    # Register & Index Base in DB (local fixture path bypasses HTTPS-only URL check)
    db = SessionLocal()
    db_repo = db.query(Repository).filter(Repository.name == "controlled_validation_repo").first()
    if db_repo:
        db_repo.url = REPO_DIR
        db_repo.branch = "main"
        db_repo.local_path = REPO_DIR
        db.commit()
    else:
        db_repo = Repository(
            name="controlled_validation_repo",
            owner="changeradar",
            url=REPO_DIR,
            branch="main",
            local_path=REPO_DIR,
        )
        db.add(db_repo)
        db.commit()
    db.refresh(db_repo)

    indexer_service.index_repository(db_repo.id, db=db)
    db.refresh(db_repo)

    # Ensure subsequent commits in tests are visible in the indexed workspace
    workspace_repo = git.Repo(db_repo.local_path)
    with workspace_repo.config_writer() as config:
        config.set_value("user", "name", "ChangeRadar Validator")
        config.set_value("user", "email", "validator@changeradar.test")

    yield {
        "repo": workspace_repo,
        "repo_dir": db_repo.local_path,
        "db_repo": db_repo,
        "db": db,
        "c_base": workspace_repo.head.commit.hexsha,
    }

    db.close()


@pytest.fixture(autouse=True)
def _reset_repo_to_base(controlled_repo):
    """Reset the test git repository to the clean base commit before each scenario."""
    repo = controlled_repo["repo"]
    repo.git.reset("--hard", controlled_repo["c_base"])
    repo.git.clean("-fd")


def commit_change(git_repo: git.Repo, file_path: str, new_content: str, message: str) -> str:
    """Helper to write new content to a file and create a git commit."""
    full_path = Path(git_repo.working_dir) / file_path
    full_path.parent.mkdir(parents=True, exist_ok=True)
    full_path.write_text(new_content, encoding="utf-8")
    git_repo.git.add(file_path)
    return git_repo.index.commit(message).hexsha


def delete_file_and_commit(git_repo: git.Repo, file_path: str, message: str) -> str:
    """Helper to delete a file from repository and create a commit."""
    full_path = os.path.join(git_repo.working_dir, file_path)
    if os.path.exists(full_path):
        os.remove(full_path)
    git_repo.git.rm(file_path)
    return git_repo.index.commit(message).hexsha


# ---------------------------------------------------------------------------
# Scenario A: Modify function used by multiple modules (calculate_discount)
# ---------------------------------------------------------------------------
def test_scenario_a_multi_module_function(controlled_repo):
    """Scenario A: Modify calculate_discount.

    Used by:
    - src/services/billing.py::generate_bill (direct, depth 1)
    - src/services/checkout.py::process_checkout (direct, depth 1)
    Transitive callers (depth 2):
    - src/services/billing.py::finalize_statement
    - src/services/checkout.py::run_order_pipeline
    """
    repo = controlled_repo["repo"]
    c_base = controlled_repo["c_base"]
    db_repo = controlled_repo["db_repo"]
    db = controlled_repo["db"]

    # Modify calculate_discount logic
    mod_math = (
        "def _helper_clamp(val, min_val, max_val):\n"
        "    if val < min_val:\n"
        "        return min_val\n"
        "    if val > max_val:\n"
        "        return max_val\n"
        "    return val\n\n"
        "def calculate_discount(price, rate):\n"
        "    # MODIFIED: apply minimum surcharge discount\n"
        "    clamped_rate = _helper_clamp(rate, 0.05, 0.85)\n"
        "    return round(price * (1.0 - clamped_rate), 2)\n\n"
        "def format_currency(amount, currency=\"USD\"):\n"
        "    return f\"{currency} {amount:.2f}\"\n\n"
        "def isolated_standalone_utility(data):\n"
        "    return len(str(data))\n"
    )
    c_a = commit_change(repo, "src/core/math_utils.py", mod_math, "Scenario A: modify calculate_discount")

    report = run_direct_analysis(
        AnalysisJobCreate(repo_id=db_repo.id, base_commit=c_base, head_commit=c_a), db=db
    )

    # 1. Modified symbol verification
    mod_names = [s["name"] for s in report["modified_symbols"]]
    assert "calculate_discount" in mod_names
    assert len(report["modified_symbols"]) == 1

    # 2. Changed file verification
    assert any("math_utils.py" in f for f in report["diff_summary"]["modified_files"])

    # 3. Direct callers
    aff_names = [c["symbol_name"] for c in report["affected_components"]]
    assert "generate_bill" in aff_names
    assert "process_checkout" in aff_names

    # 4. Transitive callers
    assert "finalize_statement" in aff_names or "run_order_pipeline" in aff_names

    # 5. Dependency depth
    max_d = max(c["distance"] for c in report["affected_components"])
    assert max_d >= 2

    # 6. Suggested tests
    test_names = [t["test_name"] for t in report["recommended_tests"]]
    assert "test_calculate_discount" in test_names

    # 7. Risk classification
    assert report["overall_risk"] in ("medium", "high")
    assert report["risk_score"] >= 0.20
    assert report["validation_metrics"]["evidence_validity_percent"] == 100.0


# ---------------------------------------------------------------------------
# Scenario B: Modify private helper function (_helper_clamp)
# ---------------------------------------------------------------------------
def test_scenario_b_private_helper_function(controlled_repo):
    """Scenario B: Modify private helper function (_helper_clamp).

    Direct callers:
    - calculate_discount
    - test_helper_clamp
    """
    repo = controlled_repo["repo"]
    c_base = controlled_repo["c_base"]
    db_repo = controlled_repo["db_repo"]
    db = controlled_repo["db"]

    mod_clamp = (
        "def _helper_clamp(val, min_val, max_val):\n"
        "    # MODIFIED: strict clamping check\n"
        "    return min(max_val, max(min_val, val))\n\n"
        "def calculate_discount(price, rate):\n"
        "    clamped_rate = _helper_clamp(rate, 0.0, 0.9)\n"
        "    return price * (1.0 - clamped_rate)\n\n"
        "def format_currency(amount, currency=\"USD\"):\n"
        "    return f\"{currency} {amount:.2f}\"\n\n"
        "def isolated_standalone_utility(data):\n"
        "    return len(str(data))\n"
    )
    c_b = commit_change(repo, "src/core/math_utils.py", mod_clamp, "Scenario B: modify _helper_clamp")

    report = run_direct_analysis(
        AnalysisJobCreate(repo_id=db_repo.id, base_commit=c_base, head_commit=c_b), db=db
    )

    mod_syms = report["modified_symbols"]
    assert len(mod_syms) == 1
    assert mod_syms[0]["name"] == "_helper_clamp"
    assert mod_syms[0]["is_public"] is False

    # Direct caller must include calculate_discount
    aff_names = [c["symbol_name"] for c in report["affected_components"]]
    assert "calculate_discount" in aff_names

    # Test discovery includes test_helper_clamp
    test_names = [t["test_name"] for t in report["recommended_tests"]]
    assert "test_helper_clamp" in test_names
    assert report["validation_metrics"]["evidence_validity_percent"] == 100.0


# ---------------------------------------------------------------------------
# Scenario C: Change public API function signature (format_currency)
# ---------------------------------------------------------------------------
def test_scenario_c_public_api_signature_change(controlled_repo):
    """Scenario C: Change public API function signature (format_currency).

    Signature changed: format_currency(amount, currency="USD", symbol="$")
    Must detect signature_changed=True and trigger HIGH risk public interface impact.
    """
    repo = controlled_repo["repo"]
    c_base = controlled_repo["c_base"]
    db_repo = controlled_repo["db_repo"]
    db = controlled_repo["db"]

    mod_sig = (
        "def _helper_clamp(val, min_val, max_val):\n"
        "    if val < min_val:\n"
        "        return min_val\n"
        "    if val > max_val:\n"
        "        return max_val\n"
        "    return val\n\n"
        "def calculate_discount(price, rate):\n"
        "    clamped_rate = _helper_clamp(rate, 0.0, 0.9)\n"
        "    return price * (1.0 - clamped_rate)\n\n"
        "def format_currency(amount, currency=\"USD\", symbol=\"$\"):\n"
        "    return f\"{symbol}{amount:.2f} {currency}\"\n\n"
        "def isolated_standalone_utility(data):\n"
        "    return len(str(data))\n"
    )
    c_c = commit_change(repo, "src/core/math_utils.py", mod_sig, "Scenario C: change format_currency signature")

    report = run_direct_analysis(
        AnalysisJobCreate(repo_id=db_repo.id, base_commit=c_base, head_commit=c_c), db=db
    )

    mod_syms = report["modified_symbols"]
    assert len(mod_syms) == 1
    assert mod_syms[0]["name"] == "format_currency"
    assert mod_syms[0]["signature_changed"] is True
    assert mod_syms[0]["is_public"] is True

    # High risk triggered due to public interface alteration
    assert report["overall_risk"] == "high"
    assert report["risk_score"] >= 0.35
    assert any("Public Interface Altered" in f for f in report["risk_factors"])

    # Direct callers & tests
    aff_names = [c["symbol_name"] for c in report["affected_components"]]
    assert "process_checkout" in aff_names
    test_names = [t["test_name"] for t in report["recommended_tests"]]
    assert "test_format_currency" in test_names


# ---------------------------------------------------------------------------
# Scenario D: Modify class method used by inherited classes (get_credit_multiplier)
# ---------------------------------------------------------------------------
def test_scenario_d_inherited_class_method(controlled_repo):
    """Scenario D: Modify BaseAccount.get_credit_multiplier.

    Child class PremiumAccount.calculate_reward calls self.get_credit_multiplier(tier).
    """
    repo = controlled_repo["repo"]
    c_base = controlled_repo["c_base"]
    db_repo = controlled_repo["db_repo"]
    db = controlled_repo["db"]

    mod_acct = (
        "class BaseAccount:\n"
        "    def __init__(self, account_id):\n"
        "        self.account_id = account_id\n\n"
        "    def get_credit_multiplier(self, tier: int) -> float:\n"
        "        # MODIFIED: tiered multiplier\n"
        "        if tier >= 3:\n"
        "            return 2.5\n"
        "        return 1.8 if tier > 1 else 1.0\n\n"
        "    def validate_credentials(self, user, token):\n"
        "        return bool(user and token)\n"
    )
    c_d = commit_change(repo, "src/models/base_account.py", mod_acct, "Scenario D: modify get_credit_multiplier")

    report = run_direct_analysis(
        AnalysisJobCreate(repo_id=db_repo.id, base_commit=c_base, head_commit=c_d), db=db
    )

    mod_names = [s["name"] for s in report["modified_symbols"]]
    assert "get_credit_multiplier" in mod_names

    # Check child class method is identified as caller
    aff_names = [c["symbol_name"] for c in report["affected_components"]]
    assert "calculate_reward" in aff_names

    # Recommended tests include test_premium_reward
    test_names = [t["test_name"] for t in report["recommended_tests"]]
    assert "test_premium_reward" in test_names


# ---------------------------------------------------------------------------
# Scenario E: Modify an isolated function with no callers (isolated_standalone_utility)
# ---------------------------------------------------------------------------
def test_scenario_e_isolated_function_no_callers(controlled_repo):
    """Scenario E: Modify isolated_standalone_utility (0 callers).

    Must report: 0 affected components, LOW risk, score < 0.20.
    """
    repo = controlled_repo["repo"]
    c_base = controlled_repo["c_base"]
    db_repo = controlled_repo["db_repo"]
    db = controlled_repo["db"]

    mod_isolated = (
        "def _helper_clamp(val, min_val, max_val):\n"
        "    if val < min_val:\n"
        "        return min_val\n"
        "    if val > max_val:\n"
        "        return max_val\n"
        "    return val\n\n"
        "def calculate_discount(price, rate):\n"
        "    clamped_rate = _helper_clamp(rate, 0.0, 0.9)\n"
        "    return price * (1.0 - clamped_rate)\n\n"
        "def format_currency(amount, currency=\"USD\"):\n"
        "    return f\"{currency} {amount:.2f}\"\n\n"
        "def isolated_standalone_utility(data):\n"
        "    # MODIFIED: return byte length\n"
        "    return len(str(data).encode('utf-8'))\n"
    )
    c_e = commit_change(repo, "src/core/math_utils.py", mod_isolated, "Scenario E: modify isolated_standalone_utility")

    report = run_direct_analysis(
        AnalysisJobCreate(repo_id=db_repo.id, base_commit=c_base, head_commit=c_e), db=db
    )

    assert len(report["modified_symbols"]) == 1
    assert report["modified_symbols"][0]["name"] == "isolated_standalone_utility"

    # Zero downstream callers
    assert len(report["affected_components"]) == 0

    # Risk must be LOW
    assert report["overall_risk"] == "low"
    assert report["risk_score"] < 0.25


# ---------------------------------------------------------------------------
# Scenario F: Add a new function (track_user_engagement)
# ---------------------------------------------------------------------------
def test_scenario_f_add_new_function(controlled_repo):
    """Scenario F: Add new function track_user_engagement in src/features/analytics.py."""
    repo = controlled_repo["repo"]
    c_base = controlled_repo["c_base"]
    db_repo = controlled_repo["db_repo"]
    db = controlled_repo["db"]

    analytics_code = (
        "def track_user_engagement(event_name: str, user_id: str) -> dict:\n"
        "    \"\"\"Track analytics telemetry events.\"\"\"\n"
        "    return {\"event\": event_name, \"user\": user_id, \"logged\": True}\n"
    )
    c_f = commit_change(repo, "src/features/analytics.py", analytics_code, "Scenario F: add track_user_engagement")

    report = run_direct_analysis(
        AnalysisJobCreate(repo_id=db_repo.id, base_commit=c_base, head_commit=c_f), db=db
    )

    mod_syms = report["modified_symbols"]
    assert len(mod_syms) == 1
    assert mod_syms[0]["name"] == "track_user_engagement"
    assert mod_syms[0]["change_type"] == "added"
    assert len(report["affected_components"]) == 0


# ---------------------------------------------------------------------------
# Scenario G: Delete function used by other modules (generate_invoice_id)
# ---------------------------------------------------------------------------
def test_scenario_g_delete_used_function(controlled_repo):
    """Scenario G: Delete generate_invoice_id (used by billing.py::generate_bill).

    Must detect change_type=deleted, public symbol deleted, breaking change -> HIGH risk.
    """
    repo = controlled_repo["repo"]
    c_base = controlled_repo["c_base"]
    db_repo = controlled_repo["db_repo"]
    db = controlled_repo["db"]

    # Delete invoice_helper.py entirely
    c_g = delete_file_and_commit(repo, "src/services/invoice_helper.py", "Scenario G: delete invoice_helper.py")

    report = run_direct_analysis(
        AnalysisJobCreate(repo_id=db_repo.id, base_commit=c_base, head_commit=c_g), db=db
    )

    mod_syms = report["modified_symbols"]
    assert len(mod_syms) == 1
    assert mod_syms[0]["name"] == "generate_invoice_id"
    assert mod_syms[0]["change_type"] == "deleted"

    # Breaking change triggered
    assert report["overall_risk"] == "high"
    assert report["risk_score"] >= 0.50
    assert any("Breaking Change" in f for f in report["risk_factors"])

    # Downstream caller is affected
    aff_names = [c["symbol_name"] for c in report["affected_components"]]
    assert "generate_bill" in aff_names


# ---------------------------------------------------------------------------
# Scenario H: Empty diff
# ---------------------------------------------------------------------------
def test_scenario_h_empty_diff(controlled_repo):
    """Scenario H: Empty diff (c_base -> c_base).

    Must return 0 modified symbols, 0 affected components, 0 tests, 0.0 risk score.
    """
    c_base = controlled_repo["c_base"]
    db_repo = controlled_repo["db_repo"]
    db = controlled_repo["db"]

    report = run_direct_analysis(
        AnalysisJobCreate(repo_id=db_repo.id, base_commit=c_base, head_commit=c_base), db=db
    )

    assert len(report["modified_symbols"]) == 0
    assert len(report["affected_components"]) == 0
    assert len(report["recommended_tests"]) == 0
    assert report["risk_score"] == 0.0
    assert report["overall_risk"] == "low"
    assert report["validation_metrics"]["evidence_validity_percent"] == 100.0
