"""The daily digest: counts read as the user from each module's own list
route, the user's pending approvals, the endpoints, and the once-a-day
morning email."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest

from api.v1.ai_assistant import digest as digest_module
from api.v1.ai_assistant.digest import CHECKS, DigestCheck, build_digest
from api.v1.ai_assistant.models import (
    AIConversation,
    AIPendingAction,
    AIUserPreference,
    PendingActionStatus,
)
from api.v1.ai_assistant.tool_context import ToolContext, build_tool_context

from .conftest import reservation_required_fields

TODAY = date(2026, 12, 1)
ANYONE = ToolContext(
    user_id=uuid.uuid4(),
    company_id=uuid.uuid4(),
    is_admin=False,
    conversation_id=uuid.uuid4(),
    groups=[],
)

DRAFT_RESERVATIONS = DigestCheck(
    key="draft_reservations",
    module="facility",
    entity="reservations",
    label="Draft reservations",
    filters=lambda today, ctx: {"state": "draft"},
    link="/facility/reservations",
    ask="Which reservations are still drafts?",
)


def _ctx(db, user):
    return build_tool_context(db, user_id=user["id"], conversation_id=uuid.uuid4())


def _draft_reservation(db, room):
    from api.v1.facility.schemas import ReservationCreate, ReservationLineCreate
    from api.v1.facility.services import create_reservation

    return create_reservation(
        db,
        ReservationCreate(
            **reservation_required_fields(room),
            checkin_date="2026-11-02",
            checkout_date="2026-11-05",
            is_study_related=False,
            none_study_number=f"NS-{uuid.uuid4().hex[:6]}",
            lines=[
                ReservationLineCreate(
                    room_id=room.id, check_in="2026-11-02", check_out="2026-11-05"
                )
            ],
        ),
        company_id=room.company_id,
    )


def _pending_action(db, user_id, company_id):
    conversation = AIConversation(company_id=company_id, user_id=user_id)
    db.add(conversation)
    db.flush()
    db.add(
        AIPendingAction(
            company_id=company_id,
            conversation_id=conversation.id,
            user_id=user_id,
            tool_name="propose_echo",
            tool_call_id="call_1",
            arguments={},
            preview="x",
            status=PendingActionStatus.pending,
            expires_at=datetime.now(UTC) + timedelta(minutes=30),
        )
    )
    db.commit()


def test_every_check_names_a_real_list_and_real_filters():
    """A renamed filter or register would silently zero a digest line; fail
    here instead. Modules not mounted in this region are skipped."""
    from api.v1.ai_assistant.tools.auto import build_query
    from api.v1.ai_assistant.tools.catalog import get_catalog

    catalog = get_catalog()
    for check in CHECKS:
        module = catalog.modules.get(check.module)
        if module is None:
            continue
        op = module.entities[check.entity].operations["list"]
        build_query(op, check.filters(TODAY, ANYONE), 1)  # raises on an unknown filter


class TestBuildDigest:
    def test_counts_a_register_the_user_can_read(
        self, db, facility_ai_user, facility_room, monkeypatch
    ):
        _draft_reservation(db, facility_room)
        monkeypatch.setattr(digest_module, "CHECKS", (DRAFT_RESERVATIONS,))
        items = build_digest(db, _ctx(db, facility_ai_user), TODAY)
        drafts = [i for i in items if i.key == "draft_reservations"]
        assert drafts and drafts[0].count >= 1
        assert drafts[0].link == "/facility/reservations"

    def test_skips_a_register_the_user_cannot_read(
        self, db, ai_user, facility_room, monkeypatch
    ):
        _draft_reservation(db, facility_room)
        monkeypatch.setattr(digest_module, "CHECKS", (DRAFT_RESERVATIONS,))
        items = build_digest(db, _ctx(db, ai_user), TODAY)
        assert "draft_reservations" not in {i.key for i in items}

    def test_a_broken_check_is_skipped_not_fatal(
        self, db, facility_ai_user, facility_room, monkeypatch
    ):
        _draft_reservation(db, facility_room)
        broken = DigestCheck(
            key="broken",
            module="facility",
            entity="reservations",
            label="Broken",
            filters=lambda today, ctx: {"no_such_filter": 1},
            link="/facility",
            ask="",
        )
        monkeypatch.setattr(digest_module, "CHECKS", (broken, DRAFT_RESERVATIONS))
        keys = {i.key for i in build_digest(db, _ctx(db, facility_ai_user), TODAY)}
        assert "broken" not in keys
        assert "draft_reservations" in keys

    def test_includes_the_users_pending_approvals(self, db, ai_user, seeded_company):
        _pending_action(db, ai_user["id"], seeded_company.id)
        items = build_digest(db, _ctx(db, ai_user), TODAY)
        approvals = [i for i in items if i.key == "ai_approvals"]
        assert approvals and approvals[0].count == 1


class TestEndpoints:
    def test_digest_and_preferences(self, client, ai_user):
        response = client.get("/ai_assistant/digest", headers=ai_user["headers"])
        assert response.status_code == 200, response.text
        assert response.json()["daily_digest_email"] is False
        assert isinstance(response.json()["email_available"], bool)

        response = client.patch(
            "/ai_assistant/preferences",
            json={"daily_digest": True},
            headers=ai_user["headers"],
        )
        assert response.status_code == 200, response.text
        assert response.json() == {"daily_digest": True, "use_memory": True}
        response = client.get("/ai_assistant/preferences", headers=ai_user["headers"])
        assert response.json() == {"daily_digest": True, "use_memory": True}

    def test_needs_the_assistant(self, client, no_group_user):
        response = client.get("/ai_assistant/digest", headers=no_group_user["headers"])
        assert response.status_code == 403


class TestMorningEmail:
    @pytest.fixture
    def sent(self, monkeypatch):
        from tasks import email

        from api.v1.ai_assistant import tasks
        from core.config import config

        mails: list[tuple] = []
        # Pinned, not assumed: CI runs with the assistant switched off.
        monkeypatch.setattr(config, "FEATURE_AI_ASSISTANT", True)
        monkeypatch.setattr(tasks, "DIGEST_LOCAL_HOUR", 0)
        monkeypatch.setattr(
            email.send_email_task,
            "delay",
            lambda *args, **kwargs: mails.append((*args, kwargs)),
        )
        return mails

    def test_sends_once_a_day_to_an_opted_in_user(
        self, db, ai_user, seeded_company, sent
    ):
        from api.v1.ai_assistant.tasks import send_daily_digests

        _pending_action(db, ai_user["id"], seeded_company.id)
        db.add(
            AIUserPreference(
                user_id=ai_user["id"], company_id=seeded_company.id, daily_digest=True
            )
        )
        db.commit()

        send_daily_digests()
        mine = [m for m in sent if m[0] == ai_user["email"]]
        assert len(mine) == 1
        assert "Assistant actions waiting for your approval" in mine[0][2]
        # Named kind, so Settings → Technical → Email Configuration governs it.
        assert mine[0][3] == {
            "category": "ai_daily_digest",
            "company_id": str(seeded_company.id),
        }

        send_daily_digests()  # same day: nothing more
        assert len([m for m in sent if m[0] == ai_user["email"]]) == 1

    def test_no_email_without_opting_in(self, db, ai_user, seeded_company, sent):
        from api.v1.ai_assistant.tasks import send_daily_digests

        _pending_action(db, ai_user["id"], seeded_company.id)
        send_daily_digests()
        assert not [m for m in sent if m[0] == ai_user["email"]]


def test_counts_the_users_own_sop_readings(client, db, seeded_company):
    """An unread reading of an effective SOP shows as one to read; a user
    without SOP Tracker gets no line at all."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.sop_tracker.models import Document, Reading, SopVersion, SopVersionState
    from tests.helpers.users import bearer_for_email, create_verified_user

    def user(*groups):
        email = f"digest_{uuid.uuid4().hex[:8]}@test.com"
        row = create_verified_user(db, email=email, company_id=seeded_company.id)
        for app_name, name in (("ai_assistant", "AI Assistant User"), *groups):
            group = (
                db.query(SecurityGroup).filter_by(app_name=app_name, name=name).one()
            )
            db.add(
                UserGroup(
                    user_id=row.id, group_id=group.id, company_id=seeded_company.id
                )
            )
        db.commit()
        return {"id": row.id, "headers": bearer_for_email(email)}

    admin = user(("sop_tracker", "Document Admin"))
    reader = user(("sop_tracker", "Document User"))
    outsider = user()
    suffix = uuid.uuid4().hex[:6]
    type_row = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"Type {suffix}", "code_prefix": f"RD-{suffix}"},
        headers=admin["headers"],
    ).json()
    doc_id = client.post(
        "/sop_tracker/documents/",
        json={"name": f"Reading doc {suffix}", "type_id": type_row["id"]},
        headers=admin["headers"],
    ).json()["id"]
    doc = db.query(Document).filter(Document.id == uuid.UUID(doc_id)).one()
    version = SopVersion(
        company_id=doc.company_id,
        document_id=doc.id,
        owner_id=doc.owner_id,
        state=SopVersionState.approved,
        rev_number=1,
        is_effective=True,
    )
    db.add(version)
    db.flush()
    db.add(
        Reading(
            company_id=doc.company_id,
            user_id=reader["id"],
            version_id=version.id,
            document_id=doc.id,
            read_status="unread",
        )
    )
    db.commit()

    mine = {i.key: i for i in build_digest(db, _ctx(db, reader), TODAY)}
    assert mine["sop_readings_unread"].count == 1
    assert mine["sop_readings_unread"].link == "/sop-tracker/readings"
    theirs = {i.key for i in build_digest(db, _ctx(db, outsider), TODAY)}
    assert not any(key.startswith("sop_readings") for key in theirs)
