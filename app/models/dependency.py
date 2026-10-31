import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

DependencyType = Enum(
    "calls", "imports", "inherits", name="dependency_type"
)


class Dependency(Base):
    __tablename__ = "dependencies"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    repository_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("repositories.id"), nullable=False, index=True
    )
    caller_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("code_symbols.id"), nullable=False, index=True
    )
    callee_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("code_symbols.id"), nullable=False, index=True
    )
    dependency_type: Mapped[str] = mapped_column(DependencyType, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=datetime.utcnow
    )
