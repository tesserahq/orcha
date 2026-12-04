from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.mixins import TimestampMixin, SoftDeleteMixin
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from datetime import datetime
import uuid

from app.db import Base


class Workflow(Base, TimestampMixin, SoftDeleteMixin):
    """Workflow model for the application.
    This model represents a workflow in the system.
    """

    __tablename__ = "workflows"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(String, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    active_version_id: Mapped[UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workflow_versions.id"), nullable=True
    )
    created_by_id: Mapped[UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    last_execution_time: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    execution_status: Mapped[str | None] = mapped_column(String, nullable=True)
    execution_status_message: Mapped[str | None] = mapped_column(String, nullable=True)

    active_version = relationship("WorkflowVersion", foreign_keys=[active_version_id])
    versions = relationship(
        "WorkflowVersion",
        back_populates="workflow",
        foreign_keys="WorkflowVersion.workflow_id",
    )
    created_by = relationship("User", foreign_keys=[created_by_id])

    @property
    def trigger_event_types(self) -> list[str]:
        """Exact event subscriptions for the active version, including old nodes."""
        if not self.active_version:
            return []
        result = []
        for node in self.active_version.nodes:
            if node.kind != "orcha-nodes.base.event_received":
                continue
            parameters = node.parameters or {}
            values = parameters.get("event_types")
            values = list(values) if isinstance(values, list) else []
            values.append(parameters.get("event_type"))
            for value in values:
                if isinstance(value, str) and value and value not in result:
                    result.append(value)
        return result
