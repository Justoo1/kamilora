import uuid

import pytest

from core.security import generate_otp


@pytest.fixture
def fake_llm(monkeypatch):
    """Route the agent at a scripted provider: register FakeProvider and make
    it the deployment default. Tests queue results via FakeProvider.reset()."""
    from api.v1.ai_assistant.llm.providers.registry import PROVIDER_CLASSES
    from core.config import config

    from .fake_provider import FakeProvider

    PROVIDER_CLASSES["fake"] = FakeProvider
    monkeypatch.setattr(config, "AI_PROVIDER", "fake")
    yield FakeProvider
    PROVIDER_CLASSES.pop("fake", None)


@pytest.fixture
def echo_tool():
    """A test-only registered tool. Gated on ai_assistant.read so any chat-
    capable test user may call it without granting business-app groups."""
    from pydantic import BaseModel

    from api.v1.ai_assistant.tools.registry import _TOOLS, tool

    if "echo_tool" not in _TOOLS:

        class EchoParams(BaseModel):
            q: str

        @tool(
            name="echo_tool",
            description="echoes q back",
            required_permission=("ai_assistant", ["read"]),
        )
        def echo_tool(db, params: EchoParams, *, ctx):
            return {"echo": params.q}

    yield _TOOLS["echo_tool"]
    _TOOLS.pop("echo_tool", None)


@pytest.fixture
def seeded_company(db):
    from api.v1.company.models import Company

    existing = db.query(Company).first()
    if existing:
        return existing

    company = Company(id=uuid.uuid4(), company_name="Kamilora Test Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def _make_user(
    client,
    db,
    seeded_company,
    *,
    group_name: str | None,
    extra_groups: list[tuple[str, str]] = (),
):
    """Register + verify a user, attach them to the seeded company, optionally
    grant one ai_assistant security group plus any (app_name, group_name)
    extras (all created at startup by sync_security_groups), log in, and
    return id + headers."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    email = f"ai_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)

    user.company_id = seeded_company.id
    db.commit()

    wanted = list(extra_groups)
    if group_name is not None:
        wanted.insert(0, ("ai_assistant", group_name))
    for app_name, name in wanted:
        group = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == app_name, SecurityGroup.name == name)
            .first()
        )
        assert group is not None, f"group '{name}' ({app_name}) missing from sync"
        db.add(UserGroup(user_id=user.id, group_id=group.id))
    if wanted:
        db.commit()

    response = client.post(
        "/auth/token", data={"username": email, "password": password}
    )
    assert response.status_code == 200, response.text
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    return {"id": user.id, "email": email, "headers": headers}


@pytest.fixture
def ai_user(client, db, seeded_company):
    """A user holding "AI Assistant User" (read + create)."""
    return _make_user(client, db, seeded_company, group_name="AI Assistant User")


@pytest.fixture
def ai_user_b(client, db, seeded_company):
    """A second AI-enabled user in the SAME company — ownership tests."""
    return _make_user(client, db, seeded_company, group_name="AI Assistant User")


@pytest.fixture
def no_group_user(client, db, seeded_company):
    """Authenticated, same company, but no ai_assistant group at all."""
    return _make_user(client, db, seeded_company, group_name=None)


@pytest.fixture
def facility_ai_user(client, db, seeded_company):
    """AI Assistant User + Facility Coordinator (read, create, update) — can
    propose and approve reservation actions."""
    return _make_user(
        client,
        db,
        seeded_company,
        group_name="AI Assistant User",
        extra_groups=[("facility", "Facility Coordinator")],
    )


@pytest.fixture
def facility_room(db, seeded_company):
    """A floor + one active room, the minimum a reservation line needs."""
    from api.v1.facility.models import Floor, Room

    floor = Floor(company_id=seeded_company.id, name="Test Floor")
    db.add(floor)
    db.flush()
    room = Room(
        company_id=seeded_company.id,
        name=f"Room {uuid.uuid4().hex[:4].upper()}",
        floor_id=floor.id,
        capacity=12,
    )
    db.add(room)
    db.commit()
    db.refresh(room)
    return room


def reservation_required_fields(room) -> dict:
    """species_id + no_of_test_systems — both required on reservation create.
    The species is made in the room's own company and DB session."""
    from sqlalchemy.orm import object_session

    from api.v1.hr.models import Species

    db = object_session(room)
    species = Species(
        company_id=room.company_id, name=f"Species {uuid.uuid4().hex[:6]}"
    )
    db.add(species)
    db.commit()
    return {"species_id": str(species.id), "no_of_test_systems": 5}


@pytest.fixture
def propose_echo_tool():
    """A test-only MUTATING tool: previews deterministically, executes by
    echoing. Lets loop/flow tests exercise the pause without facility data."""
    from pydantic import BaseModel

    from api.v1.ai_assistant.tools.registry import _TOOLS, tool

    if "propose_echo" not in _TOOLS:

        class ProposeEchoParams(BaseModel):
            x: str

        def preview(db, params: "ProposeEchoParams", *, ctx) -> str:
            if params.x == "doomed":
                raise ValueError("x must not be doomed")
            return f"Will echo {params.x!r} after approval."

        @tool(
            name="propose_echo",
            description="echoes x, after user approval",
            required_permission=("ai_assistant", ["create"]),
            mutating=True,
            previewer=preview,
        )
        def propose_echo(db, params: ProposeEchoParams, *, ctx):
            return {"echoed": params.x}

    yield _TOOLS["propose_echo"]
    _TOOLS.pop("propose_echo", None)


@pytest.fixture
def ai_admin_user(client, db, seeded_company):
    """Holds "AI Assistant Admin" (read, create, manage_config)."""
    return _make_user(client, db, seeded_company, group_name="AI Assistant Admin")
