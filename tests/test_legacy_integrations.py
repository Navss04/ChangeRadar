"""Integration tests for Phase 8 endpoints: Risk Policies, Analysis History & Export."""

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from app.database import SessionLocal, init_db
from app.main import app
from app.models.analysis_job import AnalysisJob
from app.models.repository import Repository


@pytest.fixture(scope="module")
def api_client():
    init_db()
    with TestClient(app) as client:
        yield client


def test_risk_policies_crud_compare_and_import(api_client: TestClient):
    # 1. List seeds default policy
    res = api_client.get("/api/v1/risk-policies")
    assert res.status_code == 200
    policies = res.json()
    assert len(policies) >= 1
    base_policy = policies[0]

    # 2. Clone / create new version
    res_create = api_client.post(
        "/api/v1/risk-policies",
        json={
            "name": "Strict Test Policy",
            "version": "1.1.0",
            "description": "Cloned for test",
            "clone_from_id": base_policy["id"],
        },
    )
    assert res_create.status_code == 201
    created = res_create.json()
    assert created["name"] == "Strict Test Policy"
    assert created["version"] == "1.1.0"
    assert len(created["rules"]) == len(base_policy["rules"])

    # 3. Update rules
    updated_rules = list(created["rules"])
    updated_rules[0] = {**updated_rules[0], "weight": 12, "enabled": False}
    res_upd = api_client.put(
        f"/api/v1/risk-policies/{created['id']}",
        json={"rules": updated_rules},
    )
    assert res_upd.status_code == 200
    assert res_upd.json()["rules"][0]["weight"] == 12

    # 4. Activate
    res_act = api_client.put(f"/api/v1/risk-policies/{created['id']}/activate")
    assert res_act.status_code == 200
    assert res_act.json()["is_active"] is True

    # 5. Compare versions
    res_cmp = api_client.get(
        f"/api/v1/risk-policies/compare?policy_a={base_policy['id']}&policy_b={created['id']}"
    )
    assert res_cmp.status_code == 200
    cmp_data = res_cmp.json()
    assert len(cmp_data["weight_changes"]) >= 1
    assert len(cmp_data["status_changes"]) >= 1

    # 6. Import
    res_imp = api_client.post(
        "/api/v1/risk-policies/import",
        json={"name": "Imported Policy", "version": "2.0.0", "rules": updated_rules},
    )
    assert res_imp.status_code == 201
    imported = res_imp.json()

    # 7. Restore base policy active & delete test policies
    api_client.put(f"/api/v1/risk-policies/{base_policy['id']}/activate")
    assert api_client.delete(f"/api/v1/risk-policies/{created['id']}").status_code == 204
    assert api_client.delete(f"/api/v1/risk-policies/{imported['id']}").status_code == 204


def test_analysis_history_export_and_delete(api_client: TestClient):
    db = SessionLocal()
    repo = db.query(Repository).first()
    assert repo is not None, "Expected at least one repository in DB"
    job = AnalysisJob(
        repository_id=repo.id,
        base_commit="HEAD",
        head_commit="HEAD",
        status="completed",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    job_id = job.id
    repo_id = repo.id
    db.close()

    # 1. History list
    res_hist = api_client.get(f"/api/v1/analysis?repository_id={repo_id}")
    assert res_hist.status_code == 200
    ids = [j["id"] for j in res_hist.json()]
    assert job_id in ids

    # 2. Export JSON
    res_json = api_client.get(f"/api/v1/analysis/{job_id}/export/json")
    assert res_json.status_code == 200
    exported = res_json.json()
    assert exported["job_id"] == job_id
    assert "affected_components" in exported

    # 3. Export Markdown
    res_md = api_client.get(f"/api/v1/analysis/{job_id}/export/markdown")
    assert res_md.status_code == 200
    assert "# ChangeRadar Impact Report" in res_md.text
    assert "## Risk Factors" in res_md.text

    # 4. Unsupported format returns 400
    assert api_client.get(f"/api/v1/analysis/{job_id}/export/pdf").status_code == 400

    # 5. Delete job
    assert api_client.delete(f"/api/v1/analysis/{job_id}").status_code == 204
