from typing import List, Optional
from uuid import UUID
from sqlalchemy.orm import Session, selectinload
from sqlalchemy import select, update
from app.models.workflow import Workflow
from app.models.workflow_version import WorkflowVersion
from app.schemas.workflow import WorkflowCreate, WorkflowUpdate, WorkflowUpdateRequest
from app.repositories.soft_delete_repository import SoftDeleteRepository
from app.utils.db.filtering import apply_filters


class WorkflowRepository(SoftDeleteRepository[Workflow]):
    """Repository class for managing workflow CRUD operations."""

    def __init__(self, db: Session):
        """
        Initialize the workflow service.

        Args:
            db: Database session
        """
        super().__init__(db, Workflow)

    def get_workflow(self, workflow_id: UUID) -> Optional[Workflow]:
        """
        Get a single workflow by ID.

        Args:
            workflow_id: The ID of the workflow to retrieve

        Returns:
            Optional[Workflow]: The workflow or None if not found
        """
        return self.db.query(Workflow).filter(Workflow.id == workflow_id).first()

    def get_workflows(self, skip: int = 0, limit: int = 100) -> List[Workflow]:
        """
        Get a list of workflows with pagination.

        Args:
            skip: Number of records to skip
            limit: Maximum number of records to return

        Returns:
            List[Workflow]: List of workflows
        """
        return (
            self.db.query(Workflow)
            .order_by(Workflow.created_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_workflows_query(self):
        """
        Get a query for all workflows.
        This is useful for pagination with fastapi-pagination.

        Returns:
            Select: SQLAlchemy select statement for workflows
        """
        return (
            select(Workflow)
            .options(
                selectinload(Workflow.active_version).selectinload(
                    WorkflowVersion.nodes
                )
            )
            .order_by(Workflow.created_at.desc())
        )

    def get_active_workflows(self, skip: int = 0, limit: int = 100) -> List[Workflow]:
        """
        Get all active workflows.

        Args:
            skip: Number of records to skip
            limit: Maximum number of records to return

        Returns:
            List[Workflow]: List of active workflows
        """
        return (
            self.db.query(Workflow)
            .filter(Workflow.is_active)
            .order_by(Workflow.created_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def create_workflow(
        self, workflow: WorkflowCreate, created_by_id: UUID | None = None
    ) -> Workflow:
        """
        Create a new workflow.

        Args:
            workflow: The workflow data to create
            created_by_id: Optional ID of the user creating the workflow

        Returns:
            Workflow: The created workflow
        """
        # Exclude 'nodes' from model_dump as it's not a direct model attribute
        workflow_data = workflow.model_dump(exclude={"nodes"})
        db_workflow = Workflow(**workflow_data, created_by_id=created_by_id)
        self.db.add(db_workflow)
        self.db.flush()
        self.db.refresh(db_workflow)
        return db_workflow

    def update_workflow(
        self, workflow_id: UUID, workflow: WorkflowUpdate | WorkflowUpdateRequest
    ) -> Optional[Workflow]:
        """
        Update an existing workflow.

        Args:
            workflow_id: The ID of the workflow to update
            workflow: The updated workflow data (WorkflowUpdate or WorkflowUpdateRequest)

        Returns:
            Optional[Workflow]: The updated workflow or None if not found
        """
        db_workflow = self.db.query(Workflow).filter(Workflow.id == workflow_id).first()
        if db_workflow:
            # Exclude 'nodes' from model_dump as it's not a direct model attribute
            update_data = workflow.model_dump(exclude_unset=True, exclude={"nodes"})
            for key, value in update_data.items():
                setattr(db_workflow, key, value)
            self.db.flush()
            self.db.refresh(db_workflow)

        return db_workflow

    def delete_workflow(self, workflow_id: UUID) -> bool:
        """
        Soft delete a workflow.

        Args:
            workflow_id: The ID of the workflow to delete

        Returns:
            bool: True if the workflow was deleted, False otherwise
        """
        return self.delete_record(workflow_id)

    def search(self, filters: dict) -> List[Workflow]:
        """
        Search workflows based on dynamic filter criteria.

        Args:
            filters: A dictionary where keys are field names and values are either:
                - A direct value (e.g. {"name": "My Workflow"})
                - A dictionary with 'operator' and 'value' keys (e.g. {"name": {"operator": "ilike", "value": "%workflow%"}})

        Returns:
            List[Workflow]: Filtered list of workflows matching the criteria.
        """
        query = self.db.query(Workflow)
        query = apply_filters(query, Workflow, filters)
        return query.all()

    def restore_workflow(self, workflow_id: UUID) -> bool:
        """Restore a soft-deleted workflow by setting deleted_at to None."""
        return self.restore_record(workflow_id)

    def hard_delete_workflow(self, workflow_id: UUID) -> bool:
        """Permanently delete a workflow from the database."""
        return self.hard_delete_record(workflow_id)

    def get_deleted_workflows(self, skip: int = 0, limit: int = 100) -> List[Workflow]:
        """Get all soft-deleted workflows."""
        return self.get_deleted_records(skip, limit)

    def get_deleted_workflow(self, workflow_id: UUID) -> Optional[Workflow]:
        """Get a single soft-deleted workflow by ID."""
        return self.get_deleted_record(workflow_id)

    def get_workflows_deleted_after(self, date) -> List[Workflow]:
        """Get workflows deleted after a specific date."""
        return self.get_records_deleted_after(date)

    def toggle_workflow_active_status(self, workflow_id: UUID) -> Optional[Workflow]:
        """
        Toggle the active status of a workflow.

        Args:
            workflow_id: The ID of the workflow to toggle

        Returns:
            Optional[Workflow]: The updated workflow or None if not found
        """
        db_workflow = self.db.query(Workflow).filter(Workflow.id == workflow_id).first()
        if db_workflow:
            db_workflow.is_active = not db_workflow.is_active
            self.db.flush()
            self.db.refresh(db_workflow)
        return db_workflow

    def set_active_version(
        self, workflow_id: UUID, version_id: UUID
    ) -> Optional[Workflow]:
        """
        Set the active version for a workflow.
        This method ensures only one active version per workflow by:
        1. Deactivating all previous active versions for the workflow
        2. Activating the specified version
        3. Updating the workflow's active_version_id

        Args:
            workflow_id: The ID of the workflow
            version_id: The ID of the version to set as active

        Returns:
            Optional[Workflow]: The updated workflow or None if not found
        """
        db_workflow = self.db.query(Workflow).filter(Workflow.id == workflow_id).first()
        if not db_workflow:
            return None

        # Verify the version belongs to this workflow
        db_version = (
            self.db.query(WorkflowVersion)
            .filter(
                WorkflowVersion.id == version_id,
                WorkflowVersion.workflow_id == workflow_id,
            )
            .first()
        )
        if not db_version:
            raise ValueError(
                f"Workflow version {version_id} not found or does not belong to workflow {workflow_id}"
            )

        # Deactivate all active versions for this workflow
        self._execute_mutation(
            update(WorkflowVersion)
            .where(
                WorkflowVersion.workflow_id == workflow_id,
                WorkflowVersion.is_active,
            )
            .values(is_active=False)
        )

        # Activate the specified version
        db_version.is_active = db_workflow.is_active

        # Update the workflow's active_version_id
        db_workflow.active_version_id = version_id

        self.db.flush()
        self.db.refresh(db_workflow)
        return db_workflow
