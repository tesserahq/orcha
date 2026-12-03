"""Identies node: create access rules (tesserahq/orcha#211)."""

from unittest.mock import MagicMock, patch

import pytest
from tessera_sdk.clients._base.exceptions import (
    TesseraServerError,
    TesseraValidationError,
)

from app.constants.node_kinds import NODE_BY_ID
from app.constants.node_types import ExecutionContext, NodeResult
from app.nodes.identies import IDENTIES_NODE_ID, IdentiesDescription, mask_value

ALREADY_EXISTS = TesseraValidationError(
    "[IdentiesClient] /access-rules/: Access rule with kind 'email' and value "
    "'ana@example.com' already exists"
)

INVITATION_EVENT = {
    "event_type": "com.mylinden.firm.member_invitation.created",
    "event_data": {
        "invitation": {
            "id": "inv-1",
            "role": "firm_member",
            "email": "a***@example.com",
            "invited_email": "Ana@Example.com",
        }
    },
}


def _context(trigger_output: dict | None = None) -> ExecutionContext:
    ctx = ExecutionContext(
        trigger_event=INVITATION_EVENT, execution_id="exec-1", triggered_by="event"
    )
    ctx.append_result(
        NodeResult(
            node_id="trigger",
            node_name="Event Received",
            node_kind="orcha-nodes.base.event_received",
            status="success",
            input={},
            output=trigger_output if trigger_output is not None else INVITATION_EVENT,
            timestamp="2026-12-03T00:00:00+00:00",
        )
    )
    return ctx


def _node(**parameters) -> IdentiesDescription:
    defaults = {
        "resource": "access_rule",
        "operation": "create",
        "kind": "email",
        "value": {"__expr__": "{{ json.event_data.invitation.invited_email }}"},
        "note": {
            "__expr__": "Firm member invitation {{ json.event_data.invitation.id }}"
        },
    }
    return IdentiesDescription(parameters={**defaults, **parameters})


@pytest.fixture
def identies():
    with (
        patch("tessera_sdk.infra.m2m_token.M2MTokenClient") as m2m,
        patch("tessera_sdk.clients.identies.IdentiesClient") as client_class,
    ):
        m2m.return_value.get_token_sync.return_value.access_token = "m2m-token"
        client = client_class.return_value
        client._make_request.return_value = MagicMock(
            json=lambda: {"id": "rule-1", "kind": "email", "value": "ana@example.com"}
        )
        client.class_ = client_class
        yield client


def test_node_is_registered():
    assert IDENTIES_NODE_ID in NODE_BY_ID


def test_creates_an_email_rule_from_the_event(identies):
    result = _node().execute(_context())

    assert result.error is None
    identies.class_.assert_called_once_with(api_token="m2m-token")
    identies._make_request.assert_called_once_with(
        "POST",
        "/access-rules/",
        data={
            "kind": "email",
            "value": "ana@example.com",
            "note": "Firm member invitation inv-1",
        },
    )
    assert result.json[IDENTIES_NODE_ID] == {
        "access_rule": {"id": "rule-1", "kind": "email", "value": "ana@example.com"},
        "already_existed": False,
    }
    # The previous node's output passes through.
    assert result.json["event_data"] == INVITATION_EVENT["event_data"]


def test_an_existing_rule_continues_by_default(identies):
    identies._make_request.side_effect = ALREADY_EXISTS

    result = _node().execute(_context())

    assert result.error is None
    assert result.json[IDENTIES_NODE_ID]["already_existed"] is True


def test_an_existing_rule_can_fail_the_node(identies):
    identies._make_request.side_effect = ALREADY_EXISTS

    result = _node(if_exists="fail").execute(_context())

    assert result.error == "An access rule for a***@example.com already exists."


@pytest.mark.parametrize(
    "error",
    [
        TesseraValidationError("[IdentiesClient] /access-rules/: Invalid kind"),
        TesseraServerError("[IdentiesClient] Server error: 500", 500),
    ],
)
def test_other_errors_fail_the_node(identies, error):
    identies._make_request.side_effect = error

    result = _node().execute(_context())

    assert result.error.startswith("Identies error (create access rule):")
    assert IDENTIES_NODE_ID not in result.json


def test_a_missing_value_fails_without_calling_identies(identies):
    result = _node().execute(_context(trigger_output={"event_data": {}}))

    assert result.error == "Value is required."
    identies._make_request.assert_not_called()


def test_an_unknown_kind_fails(identies):
    result = _node(kind="ip").execute(_context())

    assert result.error == "Kind must be one of: email, domain."
    identies._make_request.assert_not_called()


def test_a_token_failure_fails_the_node():
    with patch("tessera_sdk.infra.m2m_token.M2MTokenClient") as m2m:
        m2m.return_value.get_token_sync.side_effect = RuntimeError("no creds")
        result = _node().execute(_context())

    assert result.error == "Identies error (token): no creds"


def test_mask_value():
    assert mask_value("email", "ana@example.com") == "a***@example.com"
    assert mask_value("domain", "example.com") == "example.com"
