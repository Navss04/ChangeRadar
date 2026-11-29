"""Pydantic schemas for GitHub Pull Requests (Phase 19.2)."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class PullRequestResponse(BaseModel):
    """API response model for a single Pull Request."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    repository_id: str
    github_pr_id: Optional[int] = None
    pr_number: int
    title: str
    description: Optional[str] = None
    author: Optional[str] = None
    state: str = "open"  # open, closed, merged
    base_branch: str
    base_sha: str
    head_branch: str
    head_sha: str
    html_url: Optional[str] = None
    draft: bool = False
    mergeable: Optional[bool] = None
    merged_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    last_synced_at: datetime


class PullRequestSyncResponse(BaseModel):
    """API response model for batch PR synchronization."""

    repository_id: str
    synced_count: int
    head_changed_count: int
    pull_requests: List[PullRequestResponse]


class RiskPolicyEvaluationResponse(BaseModel):
    """Structured evaluation result against active RiskPolicy."""

    policy_id: Optional[str] = None
    policy_name: str
    status: str  # PASSED, WARNING, FAILED
    risk_score: float
    summary: str
    rules_evaluated: List[Dict[str, Any]] = Field(default_factory=list)
    rules_triggered: List[Dict[str, Any]] = Field(default_factory=list)


class PullRequestAnalysisResponse(BaseModel):
    """API response model for PR change-impact analysis and policy evaluation."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    repository_id: str
    pull_request_id: Optional[str] = None
    pr_number: int
    base_sha: str
    head_sha: str
    status: str  # completed, failed, running
    overall_risk: str  # low, medium, high
    risk_score: float
    policy_status: str  # PASSED, WARNING, FAILED
    policy_evaluation: Dict[str, Any] = Field(default_factory=dict)
    impact_summary: Dict[str, Any] = Field(default_factory=dict)
    details: Dict[str, Any] = Field(default_factory=dict)
    error_message: Optional[str] = None
    created_at: datetime
    completed_at: Optional[datetime] = None


class PullRequestPublishResponse(BaseModel):
    """API response model for publishing PR analysis results to GitHub."""

    repository_id: str
    pr_number: int
    head_sha: str
    overall_status: str  # published, partially_published, failed
    comment_published: bool
    comment_action: Optional[str] = None  # created, updated, None
    comment_id: Optional[int] = None
    comment_url: Optional[str] = None
    status_published: bool
    status_state: Optional[str] = None  # success, neutral, failure, error
    errors: List[str] = Field(default_factory=list)
    published_at: datetime
