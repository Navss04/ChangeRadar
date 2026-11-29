"""Risk Policies endpoints: CRUD, activation, import, and version comparison."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.risk_policy import RiskPolicy

router = APIRouter()

DEFAULT_POLICY_RULES = [
    {
        "signal": "modified_symbols",
        "name": "Modified Symbols Baseline",
        "category": "architecture",
        "weight": 5,
        "enabled": True,
        "description": "5 points per modified code symbol (max 20 pts).",
        "recommendation": "Review modified function signatures and maintain modular cohesion.",
        "path_markers": [],
        "extensions": [".py", ".ts", ".js", ".go", ".java"],
    },
    {
        "signal": "public_api",
        "name": "Public Interface & Breaking Changes",
        "category": "api",
        "weight": 35,
        "enabled": True,
        "description": "50 pts for deleted public symbol, 35 pts for signature change, 15 pts for modified public symbol with callers.",
        "recommendation": "Verify backward compatibility and deprecation notices for public APIs.",
        "path_markers": ["api/", "routes/", "endpoints/"],
        "extensions": [".py", ".ts", ".js"],
    },
    {
        "signal": "affected_components",
        "name": "Downstream Blast Radius",
        "category": "architecture",
        "weight": 25,
        "enabled": True,
        "description": "15 pts (1-3), 25 pts (4-7), 40 pts (8+ affected components).",
        "recommendation": "Run integration tests against all directly calling components.",
        "path_markers": [],
        "extensions": [],
    },
    {
        "signal": "dependency_depth",
        "name": "Transitive Dependency Depth",
        "category": "architecture",
        "weight": 15,
        "enabled": True,
        "description": "5 pts (1 hop), 15 pts (2 hops), 30 pts (3+ hops).",
        "recommendation": "Ensure deeply nested caller chains are guarded by regression test suites.",
        "path_markers": [],
        "extensions": [],
    },
    {
        "signal": "critical_modules",
        "name": "Critical Path Involvement",
        "category": "security",
        "weight": 20,
        "enabled": True,
        "description": "20 pts when core/api/auth/models/payment/db/security modules have downstream or contract impact.",
        "recommendation": "Security team review recommended when auth or payment contracts change.",
        "path_markers": ["auth", "security", "payment", "db", "models"],
        "extensions": [],
    },
    {
        "signal": "test_coverage_discount",
        "name": "Verified Test Coverage Discount",
        "category": "testing",
        "weight": -10,
        "enabled": True,
        "description": "-10 pts when confirmed tests exercise affected code paths.",
        "recommendation": "Ensure test cases cover the modified symbol line ranges.",
        "path_markers": ["test", "tests", "spec"],
        "extensions": [],
    },
]


class RiskPolicyCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    version: str = Field(default="1.0.0", max_length=64)
    description: Optional[str] = None
    rules: Optional[List[Dict[str, Any]]] = None
    clone_from_id: Optional[str] = None
    is_active: bool = False


class RiskPolicyUpdate(BaseModel):
    name: Optional[str] = None
    version: Optional[str] = None
    description: Optional[str] = None
    rules: Optional[List[Dict[str, Any]]] = None


class RiskPolicyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    version: str
    description: Optional[str] = None
    is_active: bool
    rules: List[Dict[str, Any]]
    created_at: datetime
    updated_at: datetime


def _normalize_rule_descriptions(rules: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Normalize legacy rule descriptions to be language-accurate."""
    normalized = []
    for r in rules:
        r_copy = dict(r)
        desc = r_copy.get("description", "")
        if "modified Python symbol" in desc or "modified Python/TS symbol" in desc:
            r_copy["description"] = desc.replace("modified Python/TS symbol", "modified code symbol").replace("modified Python symbol", "modified code symbol")
        normalized.append(r_copy)
    return normalized


def _ensure_default_policy(db: Session) -> None:
    if db.query(RiskPolicy).count() == 0:
        default_policy = RiskPolicy(
            name="Standard ChangeRadar Policy",
            version="1.0.0",
            description="Default deterministic multi-factor risk scoring policy matching ImpactEngine weights.",
            is_active=True,
            rules=DEFAULT_POLICY_RULES,
        )
        db.add(default_policy)
        db.commit()
    else:
        active_policy = db.query(RiskPolicy).filter(RiskPolicy.is_active == True).first()
        if active_policy and (not active_policy.rules or len(active_policy.rules) == 0):
            active_policy.rules = DEFAULT_POLICY_RULES
            db.commit()
        # Migrate any legacy rule descriptions in existing policies
        for p in db.query(RiskPolicy).all():
            if p.rules:
                updated_rules = _normalize_rule_descriptions(p.rules)
                if updated_rules != p.rules:
                    p.rules = updated_rules
                    db.commit()


@router.get("", response_model=List[RiskPolicyResponse])
def list_risk_policies(db: Session = Depends(get_db)):
    """List all risk policies, seeding the default policy if none exist."""
    _ensure_default_policy(db)
    return db.query(RiskPolicy).order_by(RiskPolicy.is_active.desc(), RiskPolicy.updated_at.desc()).all()


@router.get("/compare")
def compare_risk_policies(
    policy_a: str = Query(..., description="First policy ID"),
    policy_b: str = Query(..., description="Second policy ID"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Compare rule weights and enabled statuses between two policy versions."""
    a = db.query(RiskPolicy).filter(RiskPolicy.id == policy_a).first()
    b = db.query(RiskPolicy).filter(RiskPolicy.id == policy_b).first()
    if not a or not b:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or both risk policies not found",
        )

    rules_a = {r.get("signal"): r for r in (a.rules or []) if r.get("signal")}
    rules_b = {r.get("signal"): r for r in (b.rules or []) if r.get("signal")}
    all_signals = sorted(set(rules_a.keys()) | set(rules_b.keys()))

    weight_changes = []
    status_changes = []
    for sig in all_signals:
        ra = rules_a.get(sig, {})
        rb = rules_b.get(sig, {})
        name = rb.get("name") or ra.get("name") or sig
        old_w = ra.get("weight", 0)
        new_w = rb.get("weight", 0)
        if old_w != new_w:
            weight_changes.append({"signal": sig, "name": name, "old_weight": old_w, "new_weight": new_w})
        old_en = bool(ra.get("enabled", True))
        new_en = bool(rb.get("enabled", True))
        if old_en != new_en:
            status_changes.append({"signal": sig, "name": name, "old_enabled": old_en, "new_enabled": new_en})

    return {
        "policy_a_id": a.id,
        "policy_b_id": b.id,
        "policy_a_version": f"{a.name} ({a.version})",
        "policy_b_version": f"{b.name} ({b.version})",
        "weight_changes": weight_changes,
        "status_changes": status_changes,
    }


@router.post("/import", response_model=RiskPolicyResponse, status_code=status.HTTP_201_CREATED)
def import_risk_policy(body: RiskPolicyCreate, db: Session = Depends(get_db)):
    """Import a risk policy JSON definition."""
    policy = RiskPolicy(
        name=body.name.strip(),
        version=body.version.strip() or "1.0.0",
        description=body.description,
        is_active=False,
        rules=body.rules if body.rules is not None else list(DEFAULT_POLICY_RULES),
    )
    db.add(policy)
    db.commit()
    db.refresh(policy)
    return policy


@router.post("", response_model=RiskPolicyResponse, status_code=status.HTTP_201_CREATED)
def create_risk_policy(body: RiskPolicyCreate, db: Session = Depends(get_db)):
    """Create a new risk policy or clone rules from an existing policy."""
    rules = body.rules
    if body.clone_from_id:
        source = db.query(RiskPolicy).filter(RiskPolicy.id == body.clone_from_id).first()
        if not source:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Source policy '{body.clone_from_id}' not found",
            )
        rules = list(source.rules or [])

    if body.is_active:
        db.query(RiskPolicy).update({RiskPolicy.is_active: False})

    policy = RiskPolicy(
        name=body.name.strip(),
        version=body.version.strip() or "1.0.0",
        description=body.description,
        is_active=body.is_active,
        rules=rules if rules is not None else list(DEFAULT_POLICY_RULES),
    )
    db.add(policy)
    db.commit()
    db.refresh(policy)
    return policy


@router.put("/{policy_id}", response_model=RiskPolicyResponse)
def update_risk_policy(policy_id: str, body: RiskPolicyUpdate, db: Session = Depends(get_db)):
    """Update a risk policy's rules or metadata."""
    policy = db.query(RiskPolicy).filter(RiskPolicy.id == policy_id).first()
    if not policy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Policy '{policy_id}' not found")

    if body.name is not None:
        policy.name = body.name.strip()
    if body.version is not None:
        policy.version = body.version.strip()
    if body.description is not None:
        policy.description = body.description
    if body.rules is not None:
        policy.rules = body.rules
    policy.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(policy)
    return policy


@router.put("/{policy_id}/activate", response_model=RiskPolicyResponse)
def activate_risk_policy(policy_id: str, db: Session = Depends(get_db)):
    """Activate a risk policy and deactivate all others."""
    policy = db.query(RiskPolicy).filter(RiskPolicy.id == policy_id).first()
    if not policy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Policy '{policy_id}' not found")

    db.query(RiskPolicy).update({RiskPolicy.is_active: False})
    policy.is_active = True
    policy.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(policy)
    return policy


@router.delete("/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_risk_policy(policy_id: str, db: Session = Depends(get_db)):
    """Delete a risk policy."""
    policy = db.query(RiskPolicy).filter(RiskPolicy.id == policy_id).first()
    if not policy:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Policy '{policy_id}' not found")
    db.delete(policy)
    db.commit()
    return None
