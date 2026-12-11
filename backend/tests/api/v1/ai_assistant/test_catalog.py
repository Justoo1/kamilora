"""Tier 0 auto catalog — route classification, policy and Tier 1 hints.

Classification runs over a small fake FastAPI app wired with the platform's
REAL guards (``require_permission`` / ``require_any_permission`` /
``require_admin``) and the real ``get_current_company``, so what is tested is
exactly how the builder reads production routes. No database is touched.
"""

import sys
import types
from uuid import UUID

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi_pagination import Page
from pydantic import BaseModel

from api.v1.ai_assistant.tools import catalog as catalog_mod
from api.v1.ai_assistant.tools import policy
from api.v1.ai_assistant.tools.catalog import (
    CatalogHintError,
    build_catalog,
    classify_path,
)
from api.v1.ai_assistant.tools.policy import Access, DataClass
from api.v1.auth.dependencies import (
    require_admin,
    require_any_permission,
    require_permission,
)
from core.dependencies import CurrentCompany

MODULE = "aicatfake"


class ThingOut(BaseModel):
    id: UUID
    name: str


class ThingIn(BaseModel):
    name: str
    note: str | None = None


def _router(*, x_ai: dict | None = None) -> APIRouter:
    router = APIRouter()
    read = [Depends(require_permission(MODULE, ["read"]))]
    create = [Depends(require_permission(MODULE, ["create"]))]
    update = [Depends(require_permission(MODULE, ["update"]))]

    @router.get("/things", response_model=Page[ThingOut], dependencies=read)
    def list_things(
        company_id: CurrentCompany, q: str | None = None, state: str | None = None
    ): ...

    @router.get(
        "/things/{thing_id}",
        response_model=ThingOut,
        dependencies=read,
        openapi_extra={"x-ai": x_ai} if x_ai else None,
    )
    def get_thing(thing_id: UUID, company_id: CurrentCompany): ...

    @router.post("/things", response_model=ThingOut, dependencies=create)
    def create_thing(body: ThingIn, company_id: CurrentCompany): ...

    @router.patch("/things/{thing_id}", response_model=ThingOut, dependencies=update)
    def update_thing(thing_id: UUID, body: ThingIn, company_id: CurrentCompany): ...

    @router.put("/things/{thing_id}", response_model=ThingOut, dependencies=update)
    def replace_thing(thing_id: UUID, body: ThingIn, company_id: CurrentCompany): ...

    @router.delete("/things/{thing_id}", dependencies=update)
    def delete_thing(thing_id: UUID, company_id: CurrentCompany): ...

    @router.post(
        "/things/{thing_id}/confirm", response_model=ThingOut, dependencies=update
    )
    def confirm_thing(thing_id: UUID, company_id: CurrentCompany): ...

    @router.post("/things/bulk-delete", dependencies=update)
    def bulk_delete(company_id: CurrentCompany): ...

    @router.get(
        "/things/{thing_id}/parts/{part_id}", response_model=ThingOut, dependencies=read
    )
    def nested(thing_id: UUID, part_id: UUID, company_id: CurrentCompany): ...

    @router.get("/dashboard", response_model=ThingOut, dependencies=read)
    def dashboard(company_id: CurrentCompany): ...

    @router.get("/open-list", response_model=list[ThingOut])
    def unguarded(company_id: CurrentCompany): ...

    @router.get("/admin-list", response_model=list[ThingOut])
    def admin_only(company_id: CurrentCompany, _=Depends(require_admin)): ...

    @router.get("/unscoped", response_model=list[ThingOut], dependencies=read)
    def unscoped(): ...

    @router.get("/byparam", response_model=list[ThingOut], dependencies=read)
    def tenant_param(company_id: UUID | None = None): ...

    @router.get(
        "/shared",
        response_model=list[ThingOut],
        dependencies=[
            Depends(require_any_permission((MODULE, ["read"]), ("other", ["read"])))
        ],
    )
    def shared(company_id: CurrentCompany): ...

    return router


def _app(module: str = MODULE, **kw) -> FastAPI:
    app = FastAPI()
    app.include_router(_router(**kw), prefix=f"/{module}")
    return app


def _ignored(mod) -> dict[tuple[str, str], str]:
    return {(i.method, i.path): i.reason for i in mod.ignored}


@pytest.fixture
def writes_enabled(monkeypatch):
    monkeypatch.setattr(policy, "AUTO_WRITES_ENABLED", frozenset({MODULE}))


# ── Classification ───────────────────────────────────────────────────────────


def test_canonical_shapes_are_classified(writes_enabled):
    mod = build_catalog(_app()).modules[MODULE]
    things = mod.entities["things"].operations
    assert set(things) == {"list", "get", "create", "update"}
    assert things["list"].search_param == "q"
    assert [p.name for p in things["list"].filters] == ["state"]
    assert things["list"].paginated is True
    assert things["get"].id_param == "thing_id"
    assert things["create"].required_fields == ("name",)
    assert things["update"].method == "PATCH"  # PATCH preferred over PUT
    assert things["list"].permission.describe() == f"{MODULE}:read"


def test_non_canonical_routes_are_ignored_with_a_reason(writes_enabled):
    mod = build_catalog(_app()).modules[MODULE]
    ig = _ignored(mod)
    p = f"/{MODULE}"
    assert ig[("DELETE", f"{p}/things/{{thing_id}}")] == "DELETE is never exposed"
    assert "action" in ig[("POST", f"{p}/things/{{thing_id}}/confirm")]
    assert "literal sub-path" in ig[("POST", f"{p}/things/bulk-delete")]
    assert (
        ig[("GET", f"{p}/things/{{thing_id}}/parts/{{part_id}}")] == "nested resource"
    )
    assert "utility" in ig[("GET", f"{p}/dashboard")]
    assert ig[("GET", f"{p}/open-list")] == "no permission guard (authenticated-only)"
    assert ig[("GET", f"{p}/admin-list")] == "admin-only route"
    assert "get_current_company" in ig[("GET", f"{p}/unscoped")]
    assert ig[("GET", f"{p}/byparam")] == "takes company_id from the caller"
    assert "duplicate update" in ig[("PUT", f"{p}/things/{{thing_id}}")]


def test_require_any_permission_is_kept_as_alternatives():
    mod = build_catalog(_app()).modules[MODULE]
    shared = mod.entities["shared"].operations["list"]
    assert shared.permission.describe() == f"{MODULE}:read | other:read"
    assert shared.permission.apps == {MODULE, "other"}


@pytest.mark.parametrize(
    ("method", "rest", "expected"),
    [
        ("GET", "/", ("list", MODULE, None)),
        ("GET", "/{rid}", ("get", MODULE, "rid")),
        ("GET", "/audit-types", ("list", "audit_types", None)),
        ("PUT", "/x/{xid}", ("update", "x", "xid")),
        ("PATCH", "/x", "PATCH on a collection (bulk operation)"),
        ("POST", "/x/{xid}", "POST on a record (action)"),
        ("GET", "/x-options", "utility/action endpoint ('x-options')"),
        (
            "GET",
            "/bulk-operations/{oid}",
            "utility/action endpoint ('bulk-operations')",
        ),
    ],
)
def test_classify_path(method, rest, expected):
    assert classify_path(MODULE, method, rest) == expected


# ── Policy ───────────────────────────────────────────────────────────────────


def test_writes_withheld_until_enabled_for_the_module():
    mod = build_catalog(_app()).modules[MODULE]
    assert set(mod.entities["things"].operations) == {"list", "get"}
    reasons = {(w.operation.kind, w.reason) for w in mod.withheld}
    assert ("create", "auto writes not yet enabled for this module") in reasons
    assert mod.policy_access is Access.READ_WRITE
    assert mod.access is Access.READ


@pytest.mark.parametrize(
    "denied", ["synapse", "chatter", "users", "security_groups", "user_profiles"]
)
def test_denied_modules_expose_nothing(denied):
    cat = build_catalog(_app(module=denied))
    mod = cat.modules[denied]
    assert mod.access is Access.DENY
    assert mod.operations() == []
    assert denied not in {m.module for m in cat.visible_modules()}


@pytest.mark.parametrize(
    "read_only", ["qadm", "deviation_tracker", "chem_inventory", "substance_tracker"]
)
def test_read_only_modules_expose_no_writes(monkeypatch, read_only):
    # Even with the rollout switch on, policy READ wins.
    monkeypatch.setattr(policy, "AUTO_WRITES_ENABLED", frozenset({read_only}))
    mod = build_catalog(_app(module=read_only)).modules[read_only]
    kinds = {op.kind for op in mod.operations()}
    assert kinds and kinds <= {"list", "get"}


def test_effective_access_never_looser_than_policy(monkeypatch):
    monkeypatch.setattr(policy, "AUTO_WRITES_ENABLED", frozenset({"qadm", "x"}))
    assert policy.effective_access("synapse") is Access.DENY
    assert policy.effective_access("qadm") is Access.READ
    assert policy.effective_access("x") is Access.READ_WRITE
    assert policy.effective_access("x", hint_read_only=True) is Access.READ
    assert policy.effective_access("x", data_class=DataClass.PERSONAL) is Access.READ


# ── Tier 1 hints ─────────────────────────────────────────────────────────────


@pytest.fixture
def fake_package(monkeypatch):
    def install(hints: dict) -> None:
        pkg = types.ModuleType(f"api.v1.{MODULE}")
        pkg.AI_HINTS = hints  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, f"api.v1.{MODULE}", pkg)

    return install


def test_module_hints_can_tighten(fake_package, writes_enabled):
    fake_package({"read_only": True, "label": "Fake Things", "aliases": ["Widgets"]})
    mod = build_catalog(_app()).modules[MODULE]
    assert mod.label == "Fake Things"
    assert mod.aliases == ("widgets",)
    assert {op.kind for op in mod.operations()} == {"list", "get"}


def test_gxp_hint_makes_writes_read_only(fake_package, writes_enabled):
    fake_package({"entities": {"things": {"data_class": "gxp"}}})
    mod = build_catalog(_app()).modules[MODULE]
    assert set(mod.entities["things"].operations) == {"list", "get"}
    assert any(w.reason == "GxP data is read-only" for w in mod.withheld)


def test_route_hint_excludes(writes_enabled):
    mod = build_catalog(_app(x_ai={"exclude": True})).modules[MODULE]
    assert "get" not in mod.entities["things"].operations
    assert any(w.reason == "excluded by hint" for w in mod.withheld)


def test_hints_cannot_loosen(fake_package):
    # There is no key that widens access; an attempt is a loud error, not a no-op.
    fake_package({"read_write": True})
    with pytest.raises(CatalogHintError):
        build_catalog(_app())
    with pytest.raises(CatalogHintError):
        build_catalog(_app(x_ai={"access": "write"}))


def test_hint_cannot_reopen_denied_module(monkeypatch):
    pkg = types.ModuleType("api.v1.synapse_hinted")
    monkeypatch.setitem(sys.modules, "api.v1.synapse", pkg)
    pkg.AI_HINTS = {"data_class": "general", "read_only": False}  # type: ignore[attr-defined]
    mod = build_catalog(_app(module="synapse")).modules["synapse"]
    assert mod.access is Access.DENY and mod.operations() == []


def test_unknown_data_class_is_rejected(fake_package):
    fake_package({"data_class": "secret"})
    with pytest.raises(CatalogHintError):
        build_catalog(_app())


def test_catalog_builds_lazily_once(monkeypatch):
    calls = []
    monkeypatch.setattr(catalog_mod, "_catalog", None)
    monkeypatch.setattr(
        "api.v1.ai_assistant.internal_app.get_internal_app",
        lambda: calls.append(1) or _app(),
    )
    first = catalog_mod.get_catalog()
    assert catalog_mod.get_catalog() is first
    assert calls == [1]
