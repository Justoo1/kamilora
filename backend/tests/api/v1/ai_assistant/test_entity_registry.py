"""Entity descriptors — registration guards, discovery, and the required_if
consistency contract (every DECLARED conditional rule must actually be
enforced by the entity's previewer, or get_model_schema is advertising a
validation that approval would not run)."""

import uuid

import pytest
from pydantic import BaseModel

from api.v1.ai_assistant.llm.schema_compat import flatten_schema
from api.v1.ai_assistant.tool_context import ToolContext
from api.v1.ai_assistant.tools.discovery import APP_META, ensure_discovered
from api.v1.ai_assistant.tools.entities import (
    _ENTITIES,
    EntityOp,
    EntityRouteError,
    ai_entity,
    get_entity,
    user_operations,
    user_writable_ops,
)

_FORBIDDEN_PROPERTY_NAMES = {"company_id", "user_id", "user"}


def _ctx(groups: list[dict], *, is_admin: bool = False) -> ToolContext:
    return ToolContext(
        user_id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        is_admin=is_admin,
        conversation_id=uuid.uuid4(),
        groups=groups,
    )


class TestRegistrationGuards:
    def _op(self, permission):
        class P(BaseModel):
            x: str = ""

        return EntityOp(
            params=P,
            permission=permission,
            handler=lambda db, p, *, ctx: {},
            previewer=lambda db, p, *, ctx: "ok",
        )

    def test_permission_must_belong_to_the_module(self):
        with pytest.raises(TypeError, match="must belong to its own module"):
            ai_entity(
                module="alpha",
                entity="thing",
                label="Thing",
                description="x",
                create=self._op(("beta", ["create"])),
            )

    def test_required_if_demands_an_example(self):
        from api.v1.ai_assistant.tools.entities import RequiredIf

        with pytest.raises(TypeError, match="example"):
            ai_entity(
                module="alpha",
                entity="thing2",
                label="Thing",
                description="x",
                create=self._op(("alpha", ["create"])),
                required_if=(RequiredIf("x", {"y": True}),),
            )

    def test_no_operations_is_rejected(self):
        with pytest.raises(TypeError, match="no operations"):
            ai_entity(module="alpha", entity="thing3", label="T", description="x")

    def test_unknown_entity_is_a_route_error_naming_known_ones(self):
        ensure_discovered()
        with pytest.raises(EntityRouteError, match="facility.reservation"):
            get_entity("facility", "spaceship")


class TestDiscovery:
    def test_facility_descriptor_is_discovered(self):
        ensure_discovered()
        descriptor = get_entity("facility", "reservation")
        assert descriptor.create is not None and descriptor.update is not None
        assert descriptor.create.permission == ("facility", ["create"])
        assert descriptor.update.permission == ("facility", ["update"])
        assert ("facility", "reservation") in APP_META["facility"].entity_keys

    def test_user_operations_follow_permissions(self):
        ensure_discovered()
        descriptor = get_entity("facility", "reservation")
        read_only = _ctx([{"app_name": "facility", "permissions": "read"}])
        creator = _ctx([{"app_name": "facility", "permissions": "read,create"}])
        full = _ctx([{"app_name": "facility", "permissions": "read,create,update"}])
        assert user_operations(read_only, descriptor) == []
        assert user_operations(creator, descriptor) == ["create"]
        assert user_operations(full, descriptor) == ["create", "update"]
        assert not user_writable_ops(read_only)
        assert user_writable_ops(creator)


def _all_entity_descriptors():
    ensure_discovered()
    return sorted(_ENTITIES.values(), key=lambda d: (d.module, d.entity))


@pytest.mark.parametrize(
    "descriptor", _all_entity_descriptors(), ids=lambda d: f"{d.module}.{d.entity}"
)
class TestEntityConformance:
    @staticmethod
    def _property_names(schema, names: set[str]) -> None:
        if isinstance(schema, dict):
            for key, value in schema.items():
                if key == "properties" and isinstance(value, dict):
                    names.update(value.keys())
                TestEntityConformance._property_names(value, names)
        elif isinstance(schema, list):
            for item in schema:
                TestEntityConformance._property_names(item, names)

    def test_inner_schemas_are_clean(self, descriptor):
        for op in (descriptor.create, descriptor.update):
            if op is None:
                continue
            names: set[str] = set()
            self._property_names(flatten_schema(op.params.model_json_schema()), names)
            assert not (names & _FORBIDDEN_PROPERTY_NAMES)

    def test_required_if_fields_exist_in_the_create_schema(self, descriptor):
        if not descriptor.required_if:
            pytest.skip("no conditional rules")
        fields = set(descriptor.create.params.model_fields)
        for rule in descriptor.required_if:
            assert rule.field in fields, rule.field
            assert set(rule.when) <= fields, rule.when

    def test_declared_required_if_is_enforced_by_the_previewer(
        self, descriptor, db, seeded_company
    ):
        """Force each rule's condition, blank its field, run the CREATE
        previewer: it must refuse with a message naming the field — the
        schema's promise and the approval gate must agree."""
        if not descriptor.required_if:
            pytest.skip("no conditional rules")
        ctx = _ctx([], is_admin=True)
        ctx = ToolContext(
            user_id=ctx.user_id,
            company_id=seeded_company.id,
            is_admin=True,
            conversation_id=ctx.conversation_id,
            groups=[],
        )
        for rule in descriptor.required_if:
            payload = dict(descriptor.example)
            payload.update(rule.when)
            payload.pop(rule.field, None)
            params = descriptor.create.params.model_validate(payload)
            with pytest.raises(ValueError, match=rule.field):
                descriptor.create.previewer(db, params, ctx=ctx)
