"""SQLAlchemy model for Pull Request Change Impact Analysis and Risk Policy Gate Results (Phase 19.4)."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class PullRequestAnalysis(Base):
    """Stores deterministic PR impact analysis results and RiskPolicy gate evaluations."""

    __tablename__ = "pull_request_analyses"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    repository_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pull_request_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("pull_requests.id", ondelete="CASCADE"), nullable=True, index=True
    )
    pr_number: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    base_sha: Mapped[str] = mapped_column(String(64), nullable=False)
    head_sha: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="completed"  # pending, running, completed, failed
    )
    overall_risk: Mapped[str] = mapped_column(
        String(16), nullable=False, default="low"  # low, medium, high
    )
    risk_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    policy_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="PASSED"  # PASSED, WARNING, FAILED
    )

    policy_evaluation: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    impact_summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # Relationships
    repository = relationship("Repository", foreign_keys=[repository_id])
    pull_request = relationship("PullRequest", back_populates="analyses", foreign_keys=[pull_request_id])
