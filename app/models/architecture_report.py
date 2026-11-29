import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ArchitectureReport(Base):
    __tablename__ = "architecture_reports"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    repository_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("repositories.id"), nullable=False, index=True
    )
    commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    maintainability_index: Mapped[float] = mapped_column(Float, nullable=False, default=100.0)
    maintainability_rating: Mapped[str] = mapped_column(String(16), nullable=False, default="A")
    structure_summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    module_coupling: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    circular_dependencies: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    complexity_summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    duplication_summary: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    smells_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.utcnow
    )
