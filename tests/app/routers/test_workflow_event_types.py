from uuid import UUID

import pytest

from app.commands.workflow.trigger_workflows_by_event_command import (
    TriggerWorkflowsByEventCommand,
)
from app.models.workflow_execution import WorkflowExecution
from app.nodes.event_received import EVENT_RECEIVED_NODE_ID
from app.repositories.node_repository import NodeRepository


@pytest.fixture
def multi_event_workflow(client):
    response = client.post(
        "/workflows",
        json={
            "name": "Client invitations",
            "nodes": [
                {
                    "name": "Event received",
                    "kind": EVENT_RECEIVED_NODE_ID,
                    "parameters": {
                        "event_types": ["a.created", "a.resent"],
                        "event_test_payload": {"example": True},
                    },
                }
            ],
        },
    )
    assert response.status_code == 201
    return response.json()


@pytest.mark.parametrize(
    "event_type,expected_runs", [("a.created", 1), ("a.resent", 1), ("a.deleted", 0)]
)
def test_runs_for_each_subscribed_type(
    client, db, setup_event, multi_event_workflow, event_type, expected_runs
):
    setup_event.event_type = event_type
    db.flush()
    results = TriggerWorkflowsByEventCommand(db).execute(setup_event)
    results = [r for r in results if r["workflow_id"] == multi_event_workflow["id"]]
    assert len(results) == expected_runs
    if expected_runs:
        result = results[0]["result"]
        assert result["status"] == "completed"
        assert result["node_results"][0]["output"]["event_type"] == event_type
    assert (
        db.query(WorkflowExecution)
        .filter_by(workflow_id=UUID(multi_event_workflow["id"]))
        .count()
        == expected_runs
    )


@pytest.mark.parametrize(
    "parameters",
    [
        {"event_type": "a.created"},
        {"event_types": ["a.created", "a.created"]},
        {"event_types": ["a.created"], "event_type": "a.created"},
        {"event_types": ["a.resent"], "event_type": "a.created"},
    ],
)
def test_legacy_and_duplicate_stored_subscriptions_run_once(
    db, setup_event, multi_event_workflow, parameters
):
    node = NodeRepository(db).get_nodes_by_workflow_version(
        UUID(multi_event_workflow["active_version_id"])
    )[0]
    node.parameters = parameters
    setup_event.event_type = "a.created"
    db.flush()
    results = TriggerWorkflowsByEventCommand(db).execute(setup_event)
    assert (
        len([r for r in results if r["workflow_id"] == multi_event_workflow["id"]]) == 1
    )
    assert (
        db.query(WorkflowExecution)
        .filter_by(workflow_id=UUID(multi_event_workflow["id"]))
        .count()
        == 1
    )


@pytest.mark.parametrize(
    "parameters",
    [
        None,
        {},
        {"event_type": ""},
        {"event_types": []},
        {"event_types": None},
        {"event_types": "a.created"},
        {"event_types": [""]},
        {"event_types": ["   "]},
        {"event_types": [123]},
        {"event_types": ["a.created", "a.created"]},
        {"event_types": ["a.created", " a.created "]},
        {"event_types": [f"a.{i}" for i in range(21)]},
        {"event_types": [], "event_type": "a.created"},
    ],
)
@pytest.mark.parametrize("method", ["post", "put"])
def test_rejects_invalid_event_types(client, test_workflow, parameters, method):
    url = "/workflows" if method == "post" else f"/workflows/{test_workflow.id}"
    response = getattr(client, method)(
        url,
        json={
            "name": "Invalid trigger",
            "nodes": [
                {
                    "name": "Event",
                    "kind": EVENT_RECEIVED_NODE_ID,
                    "parameters": parameters,
                }
            ],
        },
    )
    assert response.status_code == 422
    assert "nodes" in response.json()["detail"][0]["loc"]


def test_exposes_event_types_in_list_detail_and_catalog(client, multi_event_workflow):
    expected = ["a.created", "a.resent"]
    assert multi_event_workflow["nodes"][0]["parameters"]["event_types"] == expected
    assert multi_event_workflow["trigger_event_types"] == expected
    detail = client.get(f"/workflows/{multi_event_workflow['id']}").json()
    assert detail["trigger_event_types"] == expected
    workflows = client.get("/workflows").json()["items"]
    assert (
        next(w for w in workflows if w["id"] == multi_event_workflow["id"])[
            "trigger_event_types"
        ]
        == expected
    )
    categories = client.get("/nodes/categories").json()["items"]
    trigger = next(
        n for c in categories for n in c["nodes"] if n["id"] == EVENT_RECEIVED_NODE_ID
    )
    prop = next(p for p in trigger["properties"] if p["name"] == "event_types")
    assert prop["type"] == "multiOptions"
    assert prop["required"] is True
    assert not any(p["name"] == "event_type" for p in trigger["properties"])


def test_edit_legacy_trigger_saves_list(client, db, multi_event_workflow):
    node = NodeRepository(db).get_nodes_by_workflow_version(
        UUID(multi_event_workflow["active_version_id"])
    )[0]
    node.parameters = {
        "event_type": "a.created",
        "event_test_payload": {"example": True},
    }
    db.flush()
    detail = client.get(f"/workflows/{multi_event_workflow['id']}").json()
    assert detail["trigger_event_types"] == ["a.created"]
    response = client.put(f"/workflows/{detail['id']}", json={"nodes": detail["nodes"]})
    assert response.status_code == 200
    assert response.json()["nodes"][0]["parameters"] == {
        "event_types": ["a.created"],
        "event_test_payload": {"example": True},
    }


def test_accepts_twenty_event_types_and_manual_payload(client):
    types = [f"a.{i}" for i in range(20)]
    response = client.post(
        "/workflows",
        json={
            "name": "Twenty types",
            "nodes": [
                {
                    "name": "Event",
                    "kind": EVENT_RECEIVED_NODE_ID,
                    "parameters": {
                        "event_types": types,
                        "event_test_payload": {"example": True},
                    },
                }
            ],
        },
    )
    assert response.status_code == 201
    result = client.post(
        f"/workflows/{response.json()['id']}/execute", json={"manual": True}
    )
    assert result.status_code == 200
    assert result.json()["node_results"][0]["output"] == {"example": True}
