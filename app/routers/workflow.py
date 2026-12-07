from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from uuid import UUID
from app.routers.utils.dependencies import get_workflow_by_id, get_current_user
from fastapi_pagination.ext.sqlalchemy import paginate
from fastapi_pagination import Page

from app.db import DbSession
from app.schemas.workflow import (
    Workflow,
    WorkflowCreate,
    WorkflowUpdateRequest,
    WorkflowWithNodes,
    WorkflowExecuteRequest,
    WorkflowExecuteResponse,
)
from app.repositories.workflow_repository import WorkflowRepository
from app.repositories.workflow_execution_repository import WorkflowExecutionRepository
from app.commands.workflow import (
    CreateWorkflowCommand,
    UpdateWorkflowCommand,
    ExecuteWorkflowCommand,
    RerunWorkflowExecutionCommand,
)
from app.repositories.node_repository import NodeRepository
from app.schemas.node import Node as NodeSchema
from app.schemas.workflow_execution import WorkflowExecution as WorkflowExecutionSchema
from app.auth.rbac import build_rbac_dependencies


async def infer_domain(request: Request) -> Optional[str]:
    return "*"


RESOURCE = "workflow"
rbac = build_rbac_dependencies(
    resource=RESOURCE,
    domain_resolver=infer_domain,
)

router = APIRouter(
    prefix="/workflows",
    tags=["workflows"],
    responses={404: {"description": "Not found"}},
)


@router.post("", response_model=WorkflowWithNodes, status_code=status.HTTP_201_CREATED)
def create_workflow(
    workflow_data: WorkflowCreate,
    db: DbSession,
    current_user: object = Depends(get_current_user),
    _authorized: bool = Depends(rbac["create"]),
):
    """Create a new workflow with its initial version."""
    command = CreateWorkflowCommand(db)
    created_workflow = command.execute(workflow_data, user_id=current_user.id)

    nodes: list = []
    if created_workflow.active_version_id:
        node_service = NodeRepository(db)
        # get_nodes_by_workflow_version returns descending by created_at; reverse for ascending order
        nodes_desc = node_service.get_nodes_by_workflow_version(
            created_workflow.active_version_id
        )
        nodes = list(reversed(nodes_desc))

    wf_schema = Workflow.model_validate(created_workflow, from_attributes=True)
    node_schemas = [NodeSchema.model_validate(n, from_attributes=True) for n in nodes]
    return WorkflowWithNodes(**wf_schema.model_dump(), nodes=node_schemas)


@router.get("", response_model=Page[Workflow])
def list_workflows(db: DbSession, _authorized: bool = Depends(rbac["read"])):
    """List all workflows."""
    return paginate(db, WorkflowRepository(db).get_workflows_query())


@router.get("/{workflow_id}", response_model=WorkflowWithNodes)
def get_workflow(
    db: DbSession,
    workflow: Workflow = Depends(get_workflow_by_id),
    _authorized: bool = Depends(rbac["read"]),
):
    """Get a workflow by ID, including ordered nodes for its active version."""
    nodes: list = []
    if workflow.active_version_id:
        node_service = NodeRepository(db)
        # get_nodes_by_workflow_version returns descending by created_at; reverse for ascending order
        nodes_desc = node_service.get_nodes_by_workflow_version(
            workflow.active_version_id
        )
        nodes = list(reversed(nodes_desc))

    wf_schema = Workflow.model_validate(workflow, from_attributes=True)
    node_schemas = [NodeSchema.model_validate(n, from_attributes=True) for n in nodes]
    return WorkflowWithNodes(**wf_schema.model_dump(), nodes=node_schemas)


@router.put("/{workflow_id}", response_model=WorkflowWithNodes)
def update_workflow(
    workflow_data: WorkflowUpdateRequest,
    db: DbSession,
    workflow: Workflow = Depends(get_workflow_by_id),
    _authorized: bool = Depends(rbac["update"]),
):
    """Update a workflow."""
    command = UpdateWorkflowCommand(db)
    updated_workflow = command.execute(workflow.id, workflow_data)

    nodes: list = []
    if updated_workflow.active_version_id:
        node_service = NodeRepository(db)
        # get_nodes_by_workflow_version returns descending by created_at; reverse for ascending order
        nodes_desc = node_service.get_nodes_by_workflow_version(
            updated_workflow.active_version_id
        )
        nodes = list(reversed(nodes_desc))

    wf_schema = Workflow.model_validate(updated_workflow, from_attributes=True)
    node_schemas = [NodeSchema.model_validate(n, from_attributes=True) for n in nodes]
    return WorkflowWithNodes(**wf_schema.model_dump(), nodes=node_schemas)


@router.delete("/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workflow(
    db: DbSession,
    workflow: Workflow = Depends(get_workflow_by_id),
    _authorized: bool = Depends(rbac["delete"]),
):
    """Delete a workflow (soft delete)."""
    WorkflowRepository(db).delete_workflow(workflow.id)
    return None


@router.post("/{workflow_id}/execute", response_model=WorkflowExecuteResponse)
def execute_workflow(
    workflow_id: UUID,
    execute_data: WorkflowExecuteRequest,
    db: DbSession,
    _authorized: bool = Depends(rbac["read"]),
):
    """Execute a workflow."""
    try:
        command = ExecuteWorkflowCommand(db)
        result = command.execute(
            workflow_id=workflow_id,
            initial_data=execute_data.initial_data,
            manual=execute_data.manual,
        )
        return WorkflowExecuteResponse(**result)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )


@router.get("/{workflow_id}/executions", response_model=Page[WorkflowExecutionSchema])
def list_workflow_executions(
    db: DbSession,
    workflow: Workflow = Depends(get_workflow_by_id),
    _authorized: bool = Depends(rbac["read"]),
):
    """List execution history for a workflow, newest first."""
    return paginate(
        db, WorkflowExecutionRepository(db).get_executions_by_workflow(workflow.id)
    )


@router.post(
    "/{workflow_id}/executions/{execution_id}/rerun",
    response_model=WorkflowExecutionSchema,
    status_code=status.HTTP_201_CREATED,
)
def rerun_workflow_execution(
    execution_id: UUID,
    db: DbSession,
    workflow: Workflow = Depends(get_workflow_by_id),
    _authorized: bool = Depends(rbac["create"]),
):
    """Run the workflow again with the trigger payload of a past execution."""
    try:
        return RerunWorkflowExecutionCommand(db).execute(workflow.id, execution_id)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
