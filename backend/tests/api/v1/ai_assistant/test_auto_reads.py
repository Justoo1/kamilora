"""Phase 3 — auto-catalog READS executed in-process, and the internal token
that authenticates them.

Two halves:

- the auth path: an internal token is accepted ONLY on a request that came
  through ``internal_asgi`` into the assistant's internal app — never by the
  web app, never without the marker, never when forged with SECRET_KEY or an
  over-long lifetime;
- the executor: list_records / get_record / search_records over a module with
  no ai_tools.py (partners), with seeded rows, a permission denial, routing
  errors, tenant isolation and Tier 2 precedence.

Rows are seeded with unique names: the test DB is shared-tenant.
"""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi import HTTPException
from starlette.testclient import TestClient

from api.v1.ai_assistant.internal_app import get_internal_app
from api.v1.ai_assistant.models import AIToolInvocation
from api.v1.ai_assistant.tool_context import ToolContext, build_tool_context
from api.v1.ai_assistant.tools import execute_tool
from api.v1.ai_assistant.tools.registry import get_tool
from api.v1.auth import service as auth_service
from api.v1.auth.service import (
    INTERNAL_TOKEN_AUDIENCE,
    INTERNAL_TOKEN_ISSUER,
    create_internal_access_token,
    verify_token,
)
from core.internal_calls import internal_asgi
from core.security import generate_otp

# ── fixtures ─────────────────────────────────────────────────────────────────


def _make_user(client, db, company, groups: list[tuple[str, str]]):
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    email = f"aicat_{uuid.uuid4().hex[:8]}@test.com"
    client.post("/auth/register", json={"email": email, "password": "TestPassword123!"})
    user = db.query(User).filter(User.email == email).first()
    client.post(
        "/auth/verify-email", json={"email": email, "otp": generate_otp(user.secret)}
    )
    db.refresh(user)
    user.company_id = company.id
    for app_name, group_name in [("ai_assistant", "AI Assistant User"), *groups]:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name, SecurityGroup.name == group_name
            )
            .one()
        )
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company.id))
    db.commit()
    db.refresh(user)
    return user


def _ctx(db, user) -> ToolContext:
    return build_tool_context(db, user_id=user.id, conversation_id=uuid.uuid4())


@pytest.fixture
def partners_reader(client, db, seeded_company):
    return _make_user(client, db, seeded_company, [("partners", "Contact User")])


@pytest.fixture
def partner(db, seeded_company):
    from api.v1.partners.models import Partner

    row = Partner(company_id=seeded_company.id, name=f"AICAT-{uuid.uuid4().hex[:10]}")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def foreign_partner(db):
    """A partner in ANOTHER tenant — must never be reachable."""
    from api.v1.company.models import Company
    from api.v1.partners.models import Partner

    other = Company(id=uuid.uuid4(), company_name=f"Other {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.flush()
    row = Partner(company_id=other.id, name=f"AICAT-FOREIGN-{uuid.uuid4().hex[:8]}")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _run(db, ctx, name, **arguments):
    return execute_tool(db, ctx, name=name, arguments=arguments)


# ── the internal token ───────────────────────────────────────────────────────


def _internal_token(user, **kw):
    return create_internal_access_token(
        user_id=user.id, email=user.email, jti=uuid.uuid4(), **kw
    )


def _bearer(token):
    return {"Authorization": f"Bearer {token}", "X-Origin": "ai-assistant"}


class TestInternalToken:
    def test_verified_only_when_allowed(self, partners_reader):
        token = _internal_token(partners_reader)
        assert verify_token(token, allow_internal=True).user_id == partners_reader.id
        with pytest.raises(HTTPException):
            verify_token(token)  # the default: every existing call site

    def test_web_app_refuses_it(self, client, partners_reader):
        """The uvicorn-served app never accepts an internal token — even with
        the X-Origin header, even with the marker key smuggled as a header or
        query string."""
        token = _internal_token(partners_reader)
        headers = {**_bearer(token), "kamilora.internal_call": "1"}
        response = client.get(
            "/partners/", headers=headers, params={"kamilora.internal_call": 1}
        )
        assert response.status_code in (400, 401), response.text

    def test_internal_app_refuses_it_without_the_marker(self, partners_reader):
        direct = TestClient(get_internal_app(), raise_server_exceptions=False)
        response = direct.get(
            "/partners/", headers=_bearer(_internal_token(partners_reader))
        )
        assert response.status_code in (400, 401), response.text

    def test_marker_alone_is_not_enough(self, app, partners_reader):
        """The marker on the WEB app (no accept_internal_tokens flag) fails."""
        marked_web = TestClient(internal_asgi(app), raise_server_exceptions=False)
        response = marked_web.get(
            "/partners/", headers=_bearer(_internal_token(partners_reader))
        )
        assert response.status_code in (400, 401), response.text

    def test_marker_and_internal_app_accept_it(self, partners_reader):
        marked = TestClient(
            internal_asgi(get_internal_app()), raise_server_exceptions=False
        )
        response = marked.get(
            "/partners/", headers=_bearer(_internal_token(partners_reader))
        )
        assert response.status_code == 200, response.text

    def test_forged_or_overlong_tokens_are_refused(self, partners_reader):
        now = datetime.now(UTC)
        claims = {
            "sub": partners_reader.email,
            "id": str(partners_reader.id),
            "aud": INTERNAL_TOKEN_AUDIENCE,
            "iss": INTERNAL_TOKEN_ISSUER,
            "jti": str(uuid.uuid4()),
            "iat": now,
            "exp": now + timedelta(seconds=30),
        }
        # Signed with SECRET_KEY instead of the derived key.
        forged = jwt.encode(claims, auth_service.SECRET_KEY, algorithm="HS256")
        with pytest.raises(HTTPException):
            verify_token(forged, allow_internal=True)
        key = auth_service._internal_signing_key()
        overlong = jwt.encode(
            {**claims, "exp": now + timedelta(seconds=600)}, key, algorithm="HS256"
        )
        with pytest.raises(HTTPException):
            verify_token(overlong, allow_internal=True)
        expired = jwt.encode(
            {
                **claims,
                "iat": now - timedelta(seconds=90),
                "exp": now - timedelta(seconds=30),
            },
            key,
            algorithm="HS256",
        )
        with pytest.raises(HTTPException):
            verify_token(expired, allow_internal=True)
        no_jti = jwt.encode(
            {k: v for k, v in claims.items() if k != "jti"}, key, algorithm="HS256"
        )
        with pytest.raises(HTTPException):
            verify_token(no_jti, allow_internal=True)

    def test_mint_refuses_long_ttl(self, partners_reader):
        with pytest.raises(ValueError):
            _internal_token(partners_reader, ttl_seconds=61)

    def test_route_rechecks_permission_in_process(self, client, db, seeded_company):
        """Defence in depth: even a direct in-process call (bypassing the
        executor) is denied by the route's own guard."""
        from api.v1.ai_assistant.inprocess import RouteCallError, call_route

        outsider = _make_user(client, db, seeded_company, [])
        with pytest.raises(RouteCallError) as exc:
            call_route(db, _ctx(db, outsider), "GET", "/partners/")
        assert exc.value.status == 403


# ── executor: reads ──────────────────────────────────────────────────────────


class TestAutoReads:
    def test_list_records_reports_totals(self, db, partners_reader, partner):
        out = _run(
            db,
            _ctx(db, partners_reader),
            "list_records",
            module="partners",
            entity="partners",
            limit=1,
        )
        assert out.status == "ok", out.content
        assert '"returned": 1' in out.content
        assert '"total_matching"' in out.content and '"rows_omitted"' in out.content

    def test_search_then_get_by_id_and_by_reference(self, db, partners_reader, partner):
        ctx = _ctx(db, partners_reader)
        found = _run(db, ctx, "search_records", module="Partners", q=partner.name)
        assert found.status == "ok", found.content
        assert (
            str(partner.id) in found.content
            # Tags too: any Contacts right reads the tag list (2026-10-21).
            and '"searched": ["partners", "tags"]' in found.content
        )

        by_id = _run(
            db,
            ctx,
            "get_record",
            module="partners",
            entity="partner",
            record=str(partner.id),
        )
        assert by_id.status == "ok", by_id.content
        assert partner.name in by_id.content

        by_ref = _run(
            db,
            ctx,
            "get_record",
            module="partners",
            entity="partners",
            record=partner.name,
        )
        assert by_ref.status == "ok", by_ref.content
        assert str(partner.id) in by_ref.content

    def test_audit_row_id_is_the_internal_token_jti(
        self, db, partners_reader, partner, monkeypatch
    ):
        minted: list[uuid.UUID] = []
        real = auth_service.create_internal_access_token

        def spy(**kw):
            minted.append(kw["jti"])
            return real(**kw)

        monkeypatch.setattr(
            "api.v1.ai_assistant.inprocess.create_internal_access_token", spy
        )
        ctx = _ctx(db, partners_reader)
        out = _run(
            db,
            ctx,
            "get_record",
            module="partners",
            entity="partners",
            record=str(partner.id),
        )
        assert out.status == "ok", out.content
        row = (
            db.query(AIToolInvocation)
            .filter(AIToolInvocation.conversation_id == ctx.conversation_id)
            .one()
        )
        assert row.status == "ok" and minted == [row.id]

    def test_tenant_isolation(self, db, partners_reader, foreign_partner):
        ctx = _ctx(db, partners_reader)
        found = _run(
            db, ctx, "search_records", module="partners", q=foreign_partner.name
        )
        assert found.status == "ok" and str(foreign_partner.id) not in found.content
        got = _run(
            db,
            ctx,
            "get_record",
            module="partners",
            entity="partners",
            record=str(foreign_partner.id),
        )
        assert got.is_error and foreign_partner.name not in got.content

    def test_entity_without_grant_is_denied(self, client, db, seeded_company):
        # A Partner Tag group opens the partners module's tag list, not its
        # partners: those still need a Contacts right.
        tags_only = _make_user(
            client, db, seeded_company, [("partner_tags", "Partner Tag User")]
        )
        out = _run(
            db,
            _ctx(db, tags_only),
            "list_records",
            module="partners",
            entity="partners",
        )
        assert out.status == "denied", out.content
        assert "'partners' app" in out.content

    def test_unknown_module_and_entity_are_correctable(self, db, partners_reader):
        ctx = _ctx(db, partners_reader)
        for module in ("nonsense", "synapse", "accounting_x"):
            out = _run(db, ctx, "list_records", module=module, entity="x")
            assert out.status == "error", out.content
            assert (
                "Modules available to you" in out.content and "partners" in out.content
            )
        out = _run(db, ctx, "list_records", module="partners", entity="widgets")
        assert out.status == "error" and "Record types you can read" in out.content

    def test_unknown_filter_is_correctable(self, db, partners_reader):
        out = _run(
            db,
            _ctx(db, partners_reader),
            "list_records",
            module="partners",
            entity="partners",
            filters={"bogus": 1},
        )
        assert out.is_error and "allowed:" in out.content

    def test_limit_is_capped_at_50(self, db, partners_reader):
        out = _run(
            db,
            _ctx(db, partners_reader),
            "list_records",
            module="partners",
            entity="partners",
            limit=51,
        )
        assert out.status == "error" and "limit" in out.content

    def test_list_apps_and_describe_include_generic_modules(self, db, partners_reader):
        ctx = _ctx(db, partners_reader)
        apps = _run(db, ctx, "list_apps")
        assert apps.status == "ok"
        assert (
            '"app": "partners"' in apps.content and '"how": "generic"' in apps.content
        )
        for hidden in ("synapse", "users", "qadm"):
            assert f'"app": "{hidden}"' not in apps.content
        described = _run(db, ctx, "get_model_schema", module="partners")
        assert described.status == "ok", described.content
        assert (
            '"read"' in described.content and '"searchable": true' in described.content
        )

    def test_open_app_on_generic_module_explains_instead_of_failing(
        self, db, partners_reader
    ):
        out = _run(db, _ctx(db, partners_reader), "open_app", app="partners")
        assert out.status == "ok", out.content
        assert "list_records" in out.content


# ── precedence + visibility (no DB user needed) ──────────────────────────────


def _synthetic(apps: list[str]) -> ToolContext:
    groups = [{"app_name": "ai_assistant", "permissions": "read,create"}]
    groups += [{"app_name": a, "permissions": "read"} for a in apps]
    return ToolContext(
        user_id=uuid.uuid4(),
        company_id=uuid.uuid4(),
        is_admin=False,
        conversation_id=uuid.uuid4(),
        groups=groups,
    )


def test_generic_reads_hidden_when_tier2_covers_everything():
    spec = get_tool("list_records")
    assert spec is not None and spec.visible is not None
    assert spec.visible(_synthetic(["accounting", "facility"])) is False
    assert spec.visible(_synthetic(["facility", "partners"])) is True


def test_tier2_search_wins_over_the_auto_path(db, seeded_company, monkeypatch):
    from api.v1.ai_assistant.tools import auto

    def boom(*a, **k):
        raise AssertionError("auto search must not run for a module with AI_APP_SEARCH")

    monkeypatch.setattr(auto, "run_search", boom)
    ctx = _synthetic(["facility"])
    out = execute_tool(
        db, ctx, name="search_records", arguments={"module": "facility", "q": "zz-none"}
    )
    assert out.status == "ok", out.content
    assert '"searched"' not in out.content


def test_search_on_module_without_text_search_names_the_filters(
    db, client, seeded_company
):
    # Every business module's lists now take `q` (CLAUDE.md, "Every module has
    # search"); Sequences — a platform config list — is the one left without.
    out = _run(
        db, _synthetic(["sequences"]), "search_records", module="sequences", q="inv"
    )
    assert out.status == "error", out.content
    assert "no text search" in out.content and "list_records" in out.content


def test_deviation_found_by_its_number(db, client, seeded_company):
    """The incident, end to end: a Deviation Tracker record found by the
    number the user quoted — by search_records and by get_record."""
    from api.v1.deviation_tracker.services.lookups import (
        seed_glp_subsections_for_company,
    )
    from api.v1.sequences.seed import seed_sequences_for_company

    from .conftest import _make_user as make_http_user

    seed_sequences_for_company(db, seeded_company.id)
    seed_glp_subsections_for_company(db, seeded_company.id)
    db.commit()
    reporter = make_http_user(
        client,
        db,
        seeded_company,
        group_name="AI Assistant User",
        extra_groups=[("deviation_tracker", "Deviation Reporter")],
    )
    from api.v1.deviation_tracker.models import DeviationCategory

    category = DeviationCategory(
        company_id=seeded_company.id,
        code=f"AI{uuid.uuid4().hex[:6]}",
        name=f"Equipment {uuid.uuid4().hex[:6]}",
    )
    db.add(category)
    db.commit()
    created = client.post(
        "/deviation_tracker/deviations",
        headers=reporter["headers"],
        json={
            "record_type": "deviation",
            "description": f"Incubator drift {uuid.uuid4().hex[:8]}",
            "date_of_occurrence": "2026-01-01",
            "category_id": str(category.id),
        },
    )
    assert created.status_code == 200, created.text
    number, record_id = created.json()["deviation_number"], created.json()["id"]
    assert number.startswith("DEV-")

    ctx = build_tool_context(db, user_id=reporter["id"], conversation_id=uuid.uuid4())
    found = _run(db, ctx, "search_records", module="deviations", q=number)
    assert found.status == "ok", found.content
    assert (
        record_id in found.content and '"module": "deviation_tracker"' in found.content
    )

    got = _run(
        db,
        ctx,
        "get_record",
        module="Deviation Tracker",
        entity="deviation",
        record=number,
    )
    assert got.status == "ok", got.content
    assert number in got.content
    # The linked category is named, not just an id.
    assert f'"category": "{category.name}"' in got.content
