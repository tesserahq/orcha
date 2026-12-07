"""Command for rerunning a past workflow execution."""

from uuid import UUID
from sqlalchemy.orm import Session

from app.models.workflow_execution import WorkflowExecution
from app.repositories.workflow_execution_repository import WorkflowExecutionRepository
from app.commands.workflow.execute_workflow_command import ExecuteWorkflowCommand
from app.exceptions.resource_not_found_error import ResourceNotFoundError


class RerunWorkflowExecutionCommand:
    """Run a workflow again with the trigger payload of a past execution.

    The rerun uses the workflow's active version, so a fix made after the
    failure is picked up. It starts from the trigger node: nodes that
    succeeded in the original run execute again. It runs even when the
    workflow is inactive, since a rerun is a deliberate request.
    """

    def __init__(self, db: Session):
        self.db = db
        self.execution_repository = WorkflowExecutionRepository(self.db)

    def execute(self, workflow_id: UUID, execution_id: UUID) -> WorkflowExecution:
        """Rerun an execution of a workflow.

        Raises:
            ResourceNotFoundError: If the execution does not exist or belongs
                to another workflow
            ValueError: If the execution has no stored trigger payload
        """
        original = self.execution_repository.get_execution(execution_id)
        if not original or original.workflow_id != workflow_id:
            raise ResourceNotFoundError(
                f"Execution with id {execution_id} not found"
            )

        trigger_event = (original.result or {}).get("trigger_event")
        if not trigger_event:
            raise ValueError(
                f"Execution {execution_id} has no stored trigger payload to rerun"
            )

        return ExecuteWorkflowCommand(self.db).run(
            workflow_id,
            initial_data=trigger_event,
            manual=True,
            triggered_by="rerun",
            rerun_of_execution_id=original.id,
        )
