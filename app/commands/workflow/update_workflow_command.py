"""Command for updating an existing workflow."""

from uuid import UUID
from app.exceptions.resource_not_found_error import ResourceNotFoundError
from app.schemas.workflow import Workflow, WorkflowUpdateRequest
from app.schemas.workflow_version import WorkflowVersionCreate
from app.repositories.workflow_version_repository import WorkflowVersionRepository
from app.commands.workflow.workflow_command_base import WorkflowCommandBase


class UpdateWorkflowCommand(WorkflowCommandBase):
    def execute(
        self, workflow_id: UUID, workflow_data: WorkflowUpdateRequest
    ) -> Workflow:
        """Update an existing workflow and return the updated entity."""
        workflow = self.workflow_repository.get_workflow(workflow_id)
        if not workflow:
            raise ResourceNotFoundError(f"Workflow with id {workflow_id} not found")

        updated_workflow = self.workflow_repository.update_workflow(
            workflow_id, workflow_data
        )

        # Status and metadata updates do not replace the workflow graph. A
        # listing toggle supplies only is_active, without any node payload.
        if workflow_data.nodes is None:
            if (
                "is_active" in workflow_data.model_fields_set
                and updated_workflow.active_version_id
            ):
                updated_workflow = self.workflow_repository.set_active_version(
                    workflow.id, updated_workflow.active_version_id
                )
            return updated_workflow

        workflow_version = self.create_new_version(updated_workflow)

        # Create nodes and edges if provided
        self.create_nodes_and_edges(workflow_version.id, workflow_data.nodes)

        # Set the new version as the active version (deactivates previous active versions)
        updated_workflow = self.workflow_repository.set_active_version(
            workflow.id, workflow_version.id
        )

        return updated_workflow

    def create_new_version(self, workflow: Workflow):
        workflow_version_service = WorkflowVersionRepository(self.db)
        workflow_version = workflow_version_service.create_workflow_version(
            WorkflowVersionCreate(
                workflow_id=workflow.id,
                version=workflow_version_service.get_next_version(workflow.id),
                is_active=workflow.is_active,
            )
        )

        return workflow_version
