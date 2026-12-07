"""Tests for rerunning a workflow execution."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.models.workflow_execution import WorkflowExecution
from app.repositories.workflow_execution_repository import WorkflowExecutionRepository


TRIGGER_EVENT = {
    "source": "identies",
    "spec_version": "1.0",
    "event_type": "com.identies.account_owner.invited",
    "event_data": {"email": "owner@example.com"},
    "data_content_type": "application/json",
    "subject": "account_owner",
    "time": "2026-12-07T16:12:00",
}


@pytest.fixture
def workflow_with_trigger(client, test_workflow):
    response = client.put(
        f"/workflows/{test_workflow.id}",
        json={
            "nodes": [
                {
                    "name": "Event Received",
                    "kind": "orcha-nodes.base.event_received",
                    "parameters": {"event_types": [TRIGGER_EVENT["event_type"]]},
                },
            ],
        },
    )
    assert response.status_code == 200
    return test_workflow


def make_failed_execution(db, workflow, result):
    now = datetime.now(timezone.utc)
    return WorkflowExecutionRepository(db).create_execution(
        WorkflowExecution(
            workflow_id=workflow.id,
            workflow_version_id=workflow.active_version_id,
            status="error",
            triggered_by="event",
            started_at=now,
            finished_at=now,
            result=result,
            error_message="sendly: Template not found.",
        )
    )


def test_rerun_replays_the_original_trigger_event(client, db, workflow_with_trigger):
    original = make_failed_execution(
        db, workflow_with_trigger, {"trigger_event": TRIGGER_EVENT}
    )

    response = client.post(
        f"/workflows/{workflow_with_trigger.id}/executions/{original.id}/rerun"
    )

    assert response.status_code == 201
    body = response.json()
    assert body["id"] != str(original.id)
    assert body["rerun_of_execution_id"] == str(original.id)
    assert body["triggered_by"] == "rerun"
    assert body["status"] == "completed"
    assert body["workflow_version_id"] == str(workflow_with_trigger.active_version_id)
    assert body["result"]["trigger_event"] == TRIGGER_EVENT
    assert body["result"]["node_results"][0]["output"] == TRIGGER_EVENT


def test_rerun_appears_in_execution_history(client, db, workflow_with_trigger):
    original = make_failed_execution(
        db, workflow_with_trigger, {"trigger_event": TRIGGER_EVENT}
    )

    rerun = client.post(
        f"/workflows/{workflow_with_trigger.id}/executions/{original.id}/rerun"
    ).json()

    executions = client.get(f"/workflows/{workflow_with_trigger.id}/executions").json()
    ids = [item["id"] for item in executions["items"]]
    assert rerun["id"] in ids
    assert str(original.id) in ids


def test_rerun_runs_an_inactive_workflow(client, db, workflow_with_trigger):
    original = make_failed_execution(
        db, workflow_with_trigger, {"trigger_event": TRIGGER_EVENT}
    )
    workflow_with_trigger.is_active = False
    db.flush()

    response = client.post(
        f"/workflows/{workflow_with_trigger.id}/executions/{original.id}/rerun"
    )

    assert response.status_code == 201


def test_rerun_unknown_execution_returns_404(client, workflow_with_trigger):
    response = client.post(
        f"/workflows/{workflow_with_trigger.id}/executions/{uuid4()}/rerun"
    )

    assert response.status_code == 404


def test_rerun_execution_of_another_workflow_returns_404(
    client, db, workflow_with_trigger, setup_another_workflow
):
    original = make_failed_execution(
        db, workflow_with_trigger, {"trigger_event": TRIGGER_EVENT}
    )

    response = client.post(
        f"/workflows/{setup_another_workflow.id}/executions/{original.id}/rerun"
    )

    assert response.status_code == 404


@pytest.mark.parametrize("result", [None, {}, {"trigger_event": {}}])
def test_rerun_without_stored_payload_returns_400(
    client, db, workflow_with_trigger, result
):
    original = make_failed_execution(db, workflow_with_trigger, result)

    response = client.post(
        f"/workflows/{workflow_with_trigger.id}/executions/{original.id}/rerun"
    )

    assert response.status_code == 400
