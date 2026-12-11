"""The nightly digest task.

Replaces the addon's two vaccination crons, which fired only when the gap to
the due date was exactly fourteen days and set their `sent` flag only when a
recipient happened to exist.
"""

from datetime import date, timedelta
from unittest.mock import patch

from .conftest import (
    BASE,
    MANAGER_GROUPS,
    USER,
    VACCINATION_MANAGER,
    VIEWER,
    _login,
    _make_role_user,
)


def _create(client, headers, species):
    response = client.post(
        f"{BASE}/test-systems", headers=headers, json={"species_id": str(species.id)}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _vaccinate(client, headers, ts_id, *, due_in_days):
    """A rabies dose whose next due date lands `due_in_days` from today —
    negative for overdue."""
    given = date.today() + timedelta(days=due_in_days - 365)
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/vaccinations",
        headers=headers,
        json={
            "vaccine_type": "rabies",
            "given_on": given.isoformat(),
            "interval_count": 365,
            "interval_unit": "days",
        },
    )
    assert response.status_code == 201, response.text


def _run_digest():
    """Run the task with the outbound email call captured.

    Patched at `tasks.email.send_email_task`, the name the digest imports, so
    the assertion is about what the digest asked for rather than what SMTP did.
    """
    from api.v1.test_management.tasks import send_due_digest

    with patch("tasks.email.send_email_task") as mock:
        result = send_due_digest()
    return result, mock


def _calls_for(mock, addresses: set[str]) -> list:
    """Only the calls aimed at this test's own tenant.

    The task walks every company in the database, and the suite's other tenants
    are in there too. Filtering by recipient is what stops this asserting about
    somebody else's colony.
    """
    return [c for c in mock.delay.call_args_list if c.args[0] in addresses]


def test_nothing_due_sends_this_tenant_no_email(client, db, tms_company, test_system):
    """A daily "0 items need attention" is the fastest way to train somebody to
    delete the message unread, and then the one that matters goes with it."""
    creds = _make_role_user(client, db, tms_company, groups=[VACCINATION_MANAGER])
    _login(client, creds)

    _result, mock = _run_digest()
    assert _calls_for(mock, {creds["email"]}) == []


def test_an_overdue_item_reaches_the_vaccination_managers(
    client, db, tms_company, admin_headers, test_system
):
    _vaccinate(client, admin_headers, test_system["id"], due_in_days=-35)
    creds = _make_role_user(client, db, tms_company, groups=[VACCINATION_MANAGER])
    _login(client, creds)

    _result, mock = _run_digest()
    calls = _calls_for(mock, {creds["email"]})
    assert len(calls) == 1, "one email to each Vaccination Manager"
    # The subject carries the figures, so the message can be triaged from the
    # inbox without opening it.
    assert calls[0].args[1] == "1 test system item(s) due — 1 overdue"


def test_an_upcoming_item_says_due_without_saying_overdue(
    client, db, tms_company, admin_headers, test_system
):
    _vaccinate(client, admin_headers, test_system["id"], due_in_days=10)
    creds = _make_role_user(client, db, tms_company, groups=[VACCINATION_MANAGER])
    _login(client, creds)

    _result, mock = _run_digest()
    calls = _calls_for(mock, {creds["email"]})
    assert len(calls) == 1
    assert calls[0].args[1] == "1 test system item(s) due"


def test_every_vaccination_manager_is_told_not_just_the_recorder(
    client, db, tms_company, admin_headers, test_system
):
    """Not the person who recorded the vaccination — they may have left, and a
    due date is nobody's individual fault."""
    _vaccinate(client, admin_headers, test_system["id"], due_in_days=-1)
    first = _make_role_user(client, db, tms_company, groups=[VACCINATION_MANAGER])
    second = _make_role_user(
        client, db, tms_company, groups=[USER, VACCINATION_MANAGER]
    )

    _result, mock = _run_digest()
    reached = {c.args[0] for c in _calls_for(mock, {first["email"], second["email"]})}
    assert reached == {first["email"], second["email"]}


def test_only_vaccination_managers_get_it(
    client, db, tms_company, admin_headers, test_system
):
    """Odoo's reminders went to Vaccination Manager; it used to reach every
    test management group holder (QA round, 2026-10-12)."""
    _vaccinate(client, admin_headers, test_system["id"], due_in_days=-1)
    others = [
        _make_role_user(client, db, tms_company, groups=groups)
        for groups in (MANAGER_GROUPS, [USER], [VIEWER])
    ]

    _result, mock = _run_digest()
    assert _calls_for(mock, {c["email"] for c in others}) == []


def test_the_body_lists_overdue_first_with_the_animal_and_what_is_due(
    client, db, tms_company, admin_headers, species
):
    """A list of names sends the reader back to the system to find out which of
    them needs what."""
    from api.v1.test_management.dashboard import due_soon
    from api.v1.test_management.tasks import digest_email

    late = _create(client, admin_headers, species)
    soon = _create(client, admin_headers, species)
    _vaccinate(client, admin_headers, late["id"], due_in_days=-35)
    _vaccinate(client, admin_headers, soon["id"], due_in_days=10)

    items = due_soon(db, company_id=tms_company.id)
    body = digest_email(items, within_days=14)

    assert body.index("Overdue") < body.index("Due within 14 days")
    assert late["name"] in body
    assert soon["name"] in body
    assert "Rabies" in body
    assert "35 day(s) ago" in body
    assert "in 10 day(s)" in body


def test_a_company_with_nobody_to_tell_logs_it(
    client, db, tms_company, admin_headers, test_system, caplog
):
    """Silence about a due vaccination is worth a log line. The addon set its
    `sent` flag only when a recipient existed, so a company with an empty group
    re-evaluated the same rows nightly and never said anything."""
    import logging

    from api.v1.security_groups.models import UserGroup
    from api.v1.users.models import User

    _vaccinate(client, admin_headers, test_system["id"], due_in_days=-1)

    # Strip this tenant of every role holder, so the "nobody to tell" branch is
    # the one that runs for it.
    user_ids = [
        u.id for u in db.query(User.id).filter(User.company_id == tms_company.id)
    ]
    db.query(UserGroup).filter(UserGroup.user_id.in_(user_ids)).delete(
        synchronize_session=False
    )
    db.commit()

    with caplog.at_level(logging.WARNING):
        _run_digest()

    assert any(
        str(tms_company.id) in record.getMessage()
        and "no role holders" in record.getMessage()
        for record in caplog.records
    ), [r.getMessage() for r in caplog.records]
