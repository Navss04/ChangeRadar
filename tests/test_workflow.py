"""Tests for ChangeImpactWorkflow execution pipeline."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.models.repository import Repository
from app.models.user import User
from app.workflows.change_impact_workflow import ChangeImpactWorkflow


def test_workflow_end_to_end_execution():
    # In-memory DB
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    try:
        user = User(email="flow@changeradar.io", name="Workflow Tester")
        db.add(user)
        db.commit()

        repo = Repository(
            user_id=user.id,
            name="workflow-repo",
            url="https://github.com/example/workflow-repo",
            local_path=".",
            status="indexed",
        )
        db.add(repo)
        db.commit()

        # Add symbols matching Blueprint Section 9:
        # calculate_shipping (lines 10-20)
        # create_order (lines 1-15)
        # estimate_delivery (lines 20-30)
        # test_shipping_calculation (tests/test_shipping.py)
        s_shipping = CodeSymbol(
            repository_id=repo.id,
            file_path="src/orders/shipping.py",
            symbol_name="calculate_shipping",
            symbol_type="function",
            start_line=10,
            end_line=20,
        )
        s_order = CodeSymbol(
            repository_id=repo.id,
            file_path="src/orders/order.py",
            symbol_name="create_order",
            symbol_type="function",
            start_line=1,
            end_line=15,
        )
        s_delivery = CodeSymbol(
            repository_id=repo.id,
            file_path="src/orders/delivery.py",
            symbol_name="estimate_delivery",
            symbol_type="function",
            start_line=20,
            end_line=30,
        )
        s_test = CodeSymbol(
            repository_id=repo.id,
            file_path="tests/test_shipping.py",
            symbol_name="test_shipping_calculation",
            symbol_type="function",
            start_line=1,
            end_line=10,
        )
        db.add_all([s_shipping, s_order, s_delivery, s_test])
        db.commit()

        # Dependencies:
        # create_order -> calculate_shipping
        # estimate_delivery -> calculate_shipping
        # test_shipping_calculation -> calculate_shipping
        db.add(Dependency(repository_id=repo.id, caller_id=s_order.id, callee_id=s_shipping.id, dependency_type="calls"))
        db.add(Dependency(repository_id=repo.id, caller_id=s_delivery.id, callee_id=s_shipping.id, dependency_type="calls"))
        db.add(Dependency(repository_id=repo.id, caller_id=s_test.id, callee_id=s_shipping.id, dependency_type="calls"))
        db.commit()

        # Simulate git diff touching lines 12-18 of src/orders/shipping.py
        diff_ranges = {"src/orders/shipping.py": [(12, 18)]}

        workflow = ChangeImpactWorkflow()
        report = workflow.run(
            repo_id=repo.id,
            base_commit="HEAD~1",
            head_commit="HEAD",
            diff_ranges=diff_ranges,
            db=db,
        )

        assert report["modified_symbol"] == "calculate_shipping"
        assert report["risk_level"] == "high"
        assert len(report["affected_components"]) >= 2

        comp_names = [c["symbol_name"] for c in report["affected_components"]]
        assert "create_order" in comp_names
        assert "estimate_delivery" in comp_names

        # Check evidence metrics
        metrics = report["validation_metrics"]
        assert metrics["evidence_validity_score"] == 1.0
        assert metrics["unsupported_claim_rate"] == 0.0

        # Suggested verifications should include tests
        verifs = report["suggested_verification"]
        assert len(verifs) > 0

    finally:
        db.close()
