import uuid
from datetime import date

import pytest

from tests.helpers.users import bearer_for_email, create_verified_user


@pytest.fixture
def fresh_company(db):
    """A brand-new tenant with no facility data yet, for cross-tenant tests."""
    from api.v1.company.models import Company

    company = Company(
        id=uuid.uuid4(), company_name=f"Facility Test {uuid.uuid4().hex[:8]}"
    )
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def _make_role_user(client, db, company, *, groups):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"facility_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    user = create_verified_user(db, email=email, password=password)
    db.refresh(user)
    user.company_id = company.id

    for app_name, group_name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name, SecurityGroup.name == group_name
            )
            .first()
        )
        assert group is not None, f"({app_name}, {group_name}) should be auto-synced"
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company.id))

    db.commit()
    db.refresh(user)
    return {"email": email, "password": password}


def _login(client, creds):
    return bearer_for_email(creds["email"])


@pytest.fixture
def facility_admin_headers(client, db, seeded_company):
    creds = _make_role_user(
        client, db, seeded_company, groups=[("facility", "Facility Admin")]
    )
    return _login(client, creds)


@pytest.fixture
def facility_manager_headers(client, db, seeded_company):
    creds = _make_role_user(
        client, db, seeded_company, groups=[("facility", "Facility Manager")]
    )
    return _login(client, creds)


@pytest.fixture
def facility_coordinator_headers(client, db, seeded_company):
    creds = _make_role_user(
        client, db, seeded_company, groups=[("facility", "Facility Coordinator")]
    )
    return _login(client, creds)


@pytest.fixture
def facility_accountant_headers(client, db, seeded_company):
    """An accountant who also works reservations — invoicing a reservation is
    gated on Accounting's own create right, not on any Facility role."""
    creds = _make_role_user(
        client,
        db,
        seeded_company,
        groups=[
            ("facility", "Facility Coordinator"),
            ("accounting", "Accounting User"),
        ],
    )
    return _login(client, creds)


@pytest.fixture
def facility_user_headers(client, db, seeded_company):
    creds = _make_role_user(
        client, db, seeded_company, groups=[("facility", "Facility User")]
    )
    return _login(client, creds)


@pytest.fixture
def other_tenant_headers(client, db, fresh_company):
    """A Facility Admin who belongs to a DIFFERENT company — full rights, no
    business seeing the first tenant's rows."""
    creds = _make_role_user(
        client, db, fresh_company, groups=[("facility", "Facility Admin")]
    )
    return _login(client, creds)


def _make_floor(db, company, **overrides):
    from api.v1.facility.models import Floor

    floor = Floor(
        company_id=company.id, name=f"Floor {uuid.uuid4().hex[:6]}", **overrides
    )
    db.add(floor)
    db.commit()
    db.refresh(floor)
    return floor


def _make_room(db, company, floor=None, **overrides):
    from api.v1.facility.models import Room

    if floor is None:
        floor = _make_floor(db, company)
    # Roomy enough that one fixture reservation (20 test systems) fits —
    # rooms are shared by capacity, so a too-small room would block every
    # set-tentative. Capacity tests size their rooms explicitly.
    defaults = {"name": f"Room {uuid.uuid4().hex[:6]}", "capacity": 100}
    defaults.update(overrides)
    room = Room(company_id=company.id, floor_id=floor.id, **defaults)
    db.add(room)
    db.commit()
    db.refresh(room)
    return room


def _set_employee_hour_caps(db, user, *, company, daily=None, weekly=None):
    """Creates the user's Employee row if one doesn't exist yet, then sets
    daily/weekly hour caps directly. ERP-500 moved max_daily_hours /
    max_weekly_hours from a company-wide FacilityConfig singleton onto HR's
    Employee record (legacy parity with hr.employee.base), so forcing a
    deterministic cap for a test now means writing this instead of PATCHing
    a shared config row."""
    from api.v1.hr.models import Employee, EmploymentType

    employee = (
        db.query(Employee)
        .filter(Employee.user_id == user.id, Employee.company_id == company.id)
        .first()
    )
    if employee is None:
        employee = Employee(
            company_id=company.id,
            first_name="Test",
            last_name=f"Employee-{uuid.uuid4().hex[:6]}",
            employment_type=EmploymentType.full_time,
            user_id=user.id,
        )
        db.add(employee)
    if daily is not None:
        employee.max_daily_hours = daily
    if weekly is not None:
        employee.max_weekly_hours = weekly
    db.commit()
    db.refresh(employee)
    return employee


def _make_reservation(db, company, partner, **overrides):
    from api.v1.facility.models import FacilityReservation

    defaults = {
        "reservation_no": f"RES/TEST/{uuid.uuid4().hex[:8]}",
        "checkin_date": date(2026, 1, 1),
        "checkout_date": date(2026, 1, 5),
        # High enough headroom for every schedule-detail/group/child-task
        # fixture in this suite, which must not exceed the reservation's own
        # total (see create_schedule_detail's cap check).
        "no_of_test_systems": 20,
    }
    defaults.update(overrides)
    reservation = FacilityReservation(
        company_id=company.id, partner_id=partner.id, **defaults
    )
    db.add(reservation)
    db.commit()
    db.refresh(reservation)
    return reservation


def _make_reservation_line(db, company, reservation, room, **overrides):
    from api.v1.facility.models import FacilityReservationLine

    defaults = {
        "check_in": reservation.checkin_date,
        "check_out": reservation.checkout_date,
    }
    defaults.update(overrides)
    line = FacilityReservationLine(
        company_id=company.id,
        reservation_id=reservation.id,
        room_id=room.id,
        **defaults,
    )
    db.add(line)
    db.commit()
    db.refresh(line)
    return line


def _make_partner(db, company, **overrides):
    from api.v1.partners.models import Partner

    defaults = {"name": f"Sponsor {uuid.uuid4().hex[:6]}"}
    defaults.update(overrides)
    partner = Partner(company_id=company.id, **defaults)
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


def _make_room_type(db, company, **overrides):
    from api.v1.facility.models import RoomType

    defaults = {"name": f"Room Type {uuid.uuid4().hex[:6]}"}
    defaults.update(overrides)
    room_type = RoomType(company_id=company.id, **defaults)
    db.add(room_type)
    db.commit()
    db.refresh(room_type)
    return room_type


def _make_amenity(db, company, **overrides):
    from api.v1.facility.models import Amenity

    defaults = {"name": f"Amenity {uuid.uuid4().hex[:6]}"}
    defaults.update(overrides)
    amenity = Amenity(company_id=company.id, **defaults)
    db.add(amenity)
    db.commit()
    db.refresh(amenity)
    return amenity


def _make_service(db, company, **overrides):
    from api.v1.facility.models import Service

    defaults = {"name": f"Service {uuid.uuid4().hex[:6]}"}
    defaults.update(overrides)
    service = Service(company_id=company.id, **defaults)
    db.add(service)
    db.commit()
    db.refresh(service)
    return service


def _make_training_skill(db, company, **overrides):
    """HR owns the skill catalog a facility task type overlays."""
    from api.v1.hr.models import TrainingSkill

    defaults = {"name": f"Skill {uuid.uuid4().hex[:6]}"}
    defaults.update(overrides)
    skill = TrainingSkill(company_id=company.id, **defaults)
    db.add(skill)
    db.commit()
    db.refresh(skill)
    return skill


def _required_reservation_fields(record, **overrides):
    """species_id and no_of_test_systems — both required on reservation
    create. The species is made in `record`'s own company and DB session (any
    company-scoped ORM row, e.g. the room or partner being booked), so
    payload builders that only hold a room still produce a valid payload."""
    from types import SimpleNamespace

    from sqlalchemy.orm import object_session

    species = _make_species(
        object_session(record), SimpleNamespace(id=record.company_id)
    )
    fields = {"species_id": str(species.id), "no_of_test_systems": 5}
    fields.update(overrides)
    return fields


def _make_species(db, company, **overrides):
    """HR owns the species catalog a reservation's species_id points at."""
    from api.v1.hr.models import Species

    defaults = {"name": f"Species {uuid.uuid4().hex[:6]}"}
    defaults.update(overrides)
    species = Species(company_id=company.id, **defaults)
    db.add(species)
    db.commit()
    db.refresh(species)
    return species


def _make_task_type(db, company, skill=None, **overrides):
    """A task type is an overlay on an HR skill — it has no name of its own, so
    a skill is created for it when the caller doesn't supply one."""
    from api.v1.facility.models import FacilityTaskType

    if skill is None:
        skill = _make_training_skill(db, company)
    defaults = {"default_duration_minutes": 30}
    defaults.update(overrides)
    task_type = FacilityTaskType(company_id=company.id, skill_id=skill.id, **defaults)
    db.add(task_type)
    db.commit()
    db.refresh(task_type)
    return task_type


def _task_type_name(db, task_type):
    """A task type's display name lives on HR's skill, not the overlay row —
    every assertion about a rendered task-type name resolves it through here."""
    from api.v1.hr.models import TrainingSkill

    return (
        db.query(TrainingSkill.name)
        .filter(TrainingSkill.id == task_type.skill_id)
        .scalar()
    )


def _make_reservation_service_link(db, company, reservation, service, **overrides):
    from api.v1.facility.models import FacilityReservationServiceLink

    defaults = {"quantity": 1}
    defaults.update(overrides)
    link = FacilityReservationServiceLink(
        company_id=company.id,
        reservation_id=reservation.id,
        service_id=service.id,
        **defaults,
    )
    db.add(link)
    db.commit()
    db.refresh(link)
    return link


def _make_account(db, company, **overrides):
    from api.v1.accounting.models import Account, AccountType

    defaults = {
        "code": uuid.uuid4().hex[:8],
        "name": f"Account {uuid.uuid4().hex[:6]}",
        "type": AccountType.income,
    }
    defaults.update(overrides)
    account = Account(company_id=company.id, **defaults)
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


def _make_journal(db, company, **overrides):
    from api.v1.accounting.models import Journal, JournalType

    defaults = {
        "name": f"Journal {uuid.uuid4().hex[:6]}",
        "code": uuid.uuid4().hex[:6].upper(),
        "type": JournalType.sales,
    }
    defaults.update(overrides)
    journal = Journal(company_id=company.id, **defaults)
    db.add(journal)
    db.commit()
    db.refresh(journal)
    return journal
