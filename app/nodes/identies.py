"""Identies node definition.

Creates access rules, which decide who may sign up while Identies runs
invite-only. One rule serves every product: what a workflow does next (which
email to send, for instance) depends on the event that triggered it, never on
the rule.
"""

from dataclasses import dataclass, field
from typing import Any

from app.constants.node_categories import CATEGORY_ACTION_APP
from app.constants.node_property_types import NodePropertyType
from app.constants.node_types import (
    ExecutionContext,
    ExecutionData,
    Node,
    NodeDescription,
)
from app.core.logging_config import get_logger
from app.nodes.parameter_renderer import ParameterRenderer
from app.nodes.schemas.node_property import (
    DisplayOptions,
    NodeProperty,
    NodePropertyOption,
)

logger = get_logger(__name__)

IDENTIES_NODE_ID = "orcha-nodes.identies"

RULE_KINDS = ("email", "domain")
IF_EXISTS_CONTINUE = "continue"
IF_EXISTS_FAIL = "fail"

_SHOW_CREATE = DisplayOptions(
    show={"resource": ["access_rule"], "operation": ["create"]}
)


def mask_value(kind: str, value: str) -> str:
    """Hide most of an email address for logs: "ana@example.com" → "a***@example.com"."""
    if kind != "email" or "@" not in value:
        return value
    local, domain = value.split("@", 1)
    return f"{local[:1]}***@{domain}"


@dataclass
class IdentiesDescription(NodeDescription):
    """Description for the Identies node."""

    display_name: str = "Identies"
    kind: str = IDENTIES_NODE_ID
    icon: str = "fa:user-shield"
    icon_color: str = "green"
    group: list = field(default_factory=lambda: ["action_app"])
    version: int = 1
    subtitle: str = "Manage who may sign up"
    description: str = "Perform actions on Identies, the Tessera identity service."
    defaults: dict[str, Any] = field(default_factory=dict)
    credentials: list = field(default_factory=list)
    properties: list[NodeProperty] = field(
        default_factory=lambda: [
            NodeProperty(
                display_name="Resource",
                name="resource",
                type=NodePropertyType.Option,
                options=[
                    NodePropertyOption(name="Access Rule", value="access_rule"),
                ],
                default="access_rule",
                description="The resource to operate on.",
            ),
            NodeProperty(
                display_name="Operation",
                name="operation",
                type=NodePropertyType.Option,
                options=[
                    NodePropertyOption(name="Create", value="create"),
                ],
                default="create",
                description="The operation to perform.",
                display_options=DisplayOptions(show={"resource": ["access_rule"]}),
            ),
            NodeProperty(
                display_name="Kind",
                name="kind",
                type=NodePropertyType.Option,
                options=[
                    NodePropertyOption(name="Email", value="email"),
                    NodePropertyOption(name="Domain", value="domain"),
                ],
                default="email",
                description="Allow one email address, or every address at a domain.",
                display_options=_SHOW_CREATE,
            ),
            NodeProperty(
                display_name="Value",
                name="value",
                type=NodePropertyType.String,
                default="",
                required=True,
                description="The email address or domain to allow. Supports expressions.",
                placeholder="{{ json.event_data.invitation.invited_email }}",
                display_options=_SHOW_CREATE,
            ),
            NodeProperty(
                display_name="Note",
                name="note",
                type=NodePropertyType.String,
                default="",
                description="Why the rule exists, shown in Identies.",
                placeholder="Firm member invitation {{ json.event_data.invitation.id }}",
                display_options=_SHOW_CREATE,
            ),
            NodeProperty(
                display_name="If the Rule Exists",
                name="if_exists",
                type=NodePropertyType.Option,
                options=[
                    NodePropertyOption(name="Continue", value=IF_EXISTS_CONTINUE),
                    NodePropertyOption(name="Fail", value=IF_EXISTS_FAIL),
                ],
                default=IF_EXISTS_CONTINUE,
                description=(
                    "One rule serves every product, so an existing rule usually "
                    "means the person is already allowed: continue. Choose Fail "
                    "to stop the workflow instead."
                ),
                display_options=_SHOW_CREATE,
            ),
        ]
    )

    def execute(self, context: ExecutionContext) -> ExecutionData:
        resource = self.parameters.get("resource", "access_rule")
        operation = self.parameters.get("operation", "create")

        if resource == "access_rule" and operation == "create":
            return self._create_access_rule(context)

        output = context.get_previous_output()
        output.error = f"Unknown resource/operation: {resource}/{operation}"
        return output

    def _create_access_rule(self, context: ExecutionContext) -> ExecutionData:
        from tessera_sdk.clients._base.exceptions import TesseraValidationError
        from tessera_sdk.clients.identies import IdentiesClient
        from tessera_sdk.infra.m2m_token import M2MTokenClient

        p = ParameterRenderer.for_node(self.parameters, context)
        kind = p.get("kind") or "email"
        value = str(p.get("value") or "").strip()
        note = p.get("note") or None
        if_exists = p.get("if_exists") or IF_EXISTS_CONTINUE

        output = context.get_previous_output()

        if kind not in RULE_KINDS:
            output.error = f"Kind must be one of: {', '.join(RULE_KINDS)}."
            return output
        if not value:
            output.error = "Value is required."
            return output
        value = value.lower()

        try:
            m2m_token = M2MTokenClient().get_token_sync().access_token
        except Exception as e:  # noqa: BLE001 - reported as the node's error
            output.error = f"Identies error (token): {e!s}"
            return output

        masked = mask_value(kind, value)
        client = IdentiesClient(api_token=m2m_token)
        try:
            response = client._make_request(
                "POST",
                "/access-rules/",
                data={"kind": kind, "value": value, "note": note},
            )
            rule = response.json()
            output.json[self.kind] = {
                "access_rule": {
                    "id": rule.get("id"),
                    "kind": rule.get("kind", kind),
                    "value": rule.get("value", value),
                },
                "already_existed": False,
            }
        except TesseraValidationError as e:
            if "already exists" not in str(e):
                logger.warning("Identies refused an access rule for %s", masked)
                output.error = f"Identies error (create access rule): {e!s}"
            elif if_exists == IF_EXISTS_FAIL:
                output.error = f"An access rule for {masked} already exists."
            else:
                logger.info("Access rule for %s already exists", masked)
                output.json[self.kind] = {
                    "access_rule": {"id": None, "kind": kind, "value": value},
                    "already_existed": True,
                }
        except Exception as e:
            logger.exception("Failed to create an access rule for %s", masked)
            output.error = f"Identies error (create access rule): {e!s}"

        return output


NODE = Node(
    id=IDENTIES_NODE_ID,
    category=CATEGORY_ACTION_APP,
    description=IdentiesDescription(),
)
