"""Integration test for the analysis worker end-to-end pipeline."""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.analysis_job import AnalysisJob
from app.models.code_symbol import CodeSymbol
from app.models.dependency import Dependency
from app.models.impact_finding import ImpactFinding
from app.models.repository import Repository
from app.models.user import User
from app.services.graph_service import DependencyGraph
from app.services.impact_engine import ImpactEngine


def test_worker_impact_pipeline_simulation():
    # Setup test DB
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    try:
        # Create user & repo
        user = User(email="test@changeradar.io", name="Tester")
        db.add(user)
        db.commit()

        repo = Repository(
            user_id=user.id,
            name="demo-repo",
            url="https://github.com/example/demo",
            local_path=".",
            status="indexed",
        )
        db.add(repo)
        db.commit()

        # Add code symbols
        sym_shipping = CodeSymbol(
            repository_id=repo.id,
            file_path="src/shipping.py",
            symbol_name="calculate_shipping",
            symbol_type="function",
            start_line=10,
            end_line=20,
        )
        sym_order = CodeSymbol(
            repository_id=repo.id,
            file_path="src/order.py",
            symbol_name="create_order",
            symbol_type="function",
            start_line=1,
            end_line=15,
        )
        sym_test = CodeSymbol(
            repository_id=repo.id,
            file_path="tests/test_shipping.py",
            symbol_name="test_shipping_calculation",
            symbol_type="function",
            start_line=1,
            end_line=10,
        )
        db.add_all([sym_shipping, sym_order, sym_test])
        db.commit()

        # Add dependencies: create_order -> calculate_shipping, test -> calculate_shipping
        dep1 = Dependency(
            repository_id=repo.id,
            caller_id=sym_order.id,
            callee_id=sym_shipping.id,
            dependency_type="calls",
        )
        dep2 = Dependency(
            repository_id=repo.id,
            caller_id=sym_test.id,
            callee_id=sym_shipping.id,
            dependency_type="calls",
        )
        db.add_all([dep1, dep2])
        db.commit()

        # Add AnalysisJob
        job = AnalysisJob(
            repository_id=repo.id,
            base_commit="HEAD~1",
            head_commit="HEAD",
            status="pending",
        )
        db.add(job)
        db.commit()

        # Simulate change detection: lines 12-15 in src/shipping.py modified
        # This matches sym_shipping
        modified = [sym_shipping]

        # Reconstruct graph from DB
        graph = DependencyGraph()
        all_syms = db.query(CodeSymbol).filter(CodeSymbol.repository_id == repo.id).all()
        sym_lookup = {s.id: s for s in all_syms}
        for s in all_syms:
            graph.add_symbol(s.id, {"name": s.symbol_name})

        all_deps = db.query(Dependency).filter(Dependency.repository_id == repo.id).all()
        for d in all_deps:
            graph.add_dependency(d.caller_id, d.callee_id, d.dependency_type)

        # Run ImpactEngine
        engine = ImpactEngine(max_depth=3)
        report = engine.analyze(
            dependency_graph=graph,
            modified_symbols=modified,
            symbol_lookup=sym_lookup,
        )

        assert len(report.affected_components) == 1
        assert report.affected_components[0].symbol_name == "create_order"
        assert report.affected_components[0].risk_level == "high"

        assert len(report.recommended_tests) == 1
        assert report.recommended_tests[0].symbol_name == "test_shipping_calculation"

        # Persist findings
        for item in report.affected_components + report.recommended_tests:
            f = ImpactFinding(
                job_id=job.id,
                affected_symbol_id=item.symbol_id,
                impact_type="regression_test" if item.is_test else "dependency",
                risk_level=item.risk_level,
                explanation=item.explanation,
                evidence=item.evidence,
            )
            db.add(f)

        job.status = "completed"
        db.commit()

        # Check DB records
        findings = db.query(ImpactFinding).filter(ImpactFinding.job_id == job.id).all()
        assert len(findings) == 2

    finally:
        db.close()
