"""Absence notices: saving today's register emails the guardians of each
student newly marked Absent, once, when the kind is switched on.

"Today" is the pinned Thursday, 15 Jan 2026 (conftest).
"""

from unittest.mock import patch

import pytest

from api.v1.attendance.models import AttLine
from api.v1.attendance.services import notices
from api.v1.company.models import Company, EmailNotificationSetting
from core.email_settings import ATTENDANCE_ABSENCE_NOTICES

from .conftest import get_sheet, marks, post, save_sheet, thread

TODAY = "2026-01-15"
PAST_DAY = "2026-01-14"


@pytest.fixture
def sent():
    """The queued emails, as ``(to, subject, html, kwargs)``."""
    with patch.object(notices.send_email_task, "delay") as delay:
        yield delay


def _emails(delay):
    return [(c.args[0], c.args[1], c.args[2], c.kwargs) for c in delay.call_args_list]


def _switch(db, company_id, enabled):
    db.query(EmailNotificationSetting).filter(
        EmailNotificationSetting.company_id == company_id,
        EmailNotificationSetting.category == ATTENDANCE_ABSENCE_NOTICES,
    ).delete()
    db.add(
        EmailNotificationSetting(
            company_id=company_id, category=ATTENDANCE_ABSENCE_NOTICES, enabled=enabled
        )
    )
    db.commit()


def _guardian(client, headers, student_id, name, email=None, **extra):
    contact = {"name": name}
    if email:
        contact["email"] = email
    return post(
        client,
        headers,
        f"/students/{student_id}/guardians",
        {"contact": contact, **extra},
    )


@pytest.fixture
def family(client, db, school, manager, p3a):
    """Kofi: father and mother (one shared address, typed in two cases) and
    a grandmother with her own; Ama: a guardian with no email; Yaw: one
    guardian. The school's name needs escaping."""
    school.company_name = "St Mary's <Primary> & Co"
    db.commit()
    h = manager["headers"]
    kids = p3a["kids"]
    _guardian(
        client,
        h,
        kids["Kofi"]["id"],
        "Kwame Mensah",
        "dad@example.com",
        relationship_type="father",
    )
    _guardian(
        client,
        h,
        kids["Kofi"]["id"],
        "Akua <Mensah>",
        "DAD@example.com",
        relationship_type="mother",
    )
    _guardian(client, h, kids["Kofi"]["id"], "Nana Mensah", "nana@example.com")
    _guardian(client, h, kids["Ama"]["id"], "Efua Owusu")
    _guardian(client, h, kids["Yaw"]["id"], "Kojo Boateng", "kojo@example.com")
    _switch(db, school.id, True)
    return kids


def _line(sheet, kid):
    return next(ln for ln in sheet["lines"] if ln["student_id"] == kid["id"])


def test_saving_today_emails_each_guardian_address_once(
    client, db, school, teacher, p3a, family, sent
):
    th = teacher["headers"]
    sheet = save_sheet(
        client, th, p3a["id"], TODAY, marks(family, Kofi="absent", Ama="absent")
    )

    emails = _emails(sent)
    assert sorted(to.lower() for to, *_ in emails) == [
        "dad@example.com",
        "nana@example.com",
    ], "only guardians with an address, the shared one once"
    for _to, subject, body, kwargs in emails:
        assert kwargs == {
            "category": ATTENDANCE_ABSENCE_NOTICES,
            "company_id": str(school.id),
        }
        assert subject == "Kofi Mensah was absent from school on 01/15/2026"
        assert "Thursday, 01/15/2026" in body and "Primary 3A" in body
        assert "St Mary&#x27;s &lt;Primary&gt; &amp; Co" in body
        assert "<Primary>" not in body
    dad = next(b for to, _, b, _ in emails if to.lower() == "dad@example.com")
    assert "Akua &lt;Mensah&gt;" in dad and "Kwame Mensah" in dad

    assert sheet["notices_sent"] == 2 and sheet["notices_students"] == 1
    assert sheet["absence_notices_enabled"] is True
    assert _line(sheet, family["Kofi"])["guardian_notified_at"] is not None
    assert _line(sheet, family["Ama"])["guardian_notified_at"] is None
    assert _line(sheet, family["Yaw"])["guardian_notified_at"] is None

    trail = thread(client, th, "att_registers", sheet["id"])
    assert (
        "Absence notice emailed to the guardians of 1 student: Kofi Mensah.\n"
        "No guardian email address for: Ama Owusu."
    ) in trail


def test_late_and_excused_send_nothing(client, teacher, p3a, family, sent):
    sheet = save_sheet(
        client,
        teacher["headers"],
        p3a["id"],
        TODAY,
        marks(family, Kofi="late", Yaw="excused"),
    )
    assert sent.call_count == 0
    assert sheet["notices_sent"] == 0
    assert all(ln["guardian_notified_at"] is None for ln in sheet["lines"])
    assert "Absence notice" not in thread(
        client, teacher["headers"], "att_registers", sheet["id"]
    )


def test_a_past_register_emails_nobody(client, teacher, p3a, family, sent):
    sheet = save_sheet(
        client, teacher["headers"], p3a["id"], PAST_DAY, marks(family, Kofi="absent")
    )
    assert sent.call_count == 0
    assert _line(sheet, family["Kofi"])["guardian_notified_at"] is None
    trail = thread(client, teacher["headers"], "att_registers", sheet["id"])
    assert "Absence notice" not in trail and "No guardian email" not in trail


def test_an_absence_is_notified_once(client, teacher, p3a, family, sent):
    th = teacher["headers"]
    first = save_sheet(client, th, p3a["id"], TODAY, marks(family, Kofi="absent"))
    stamped = _line(first, family["Kofi"])["guardian_notified_at"]
    assert stamped and sent.call_count == 2

    again = save_sheet(
        client, th, p3a["id"], TODAY, marks(family, Kofi="absent"), notes="Resaved"
    )
    save_sheet(client, th, p3a["id"], TODAY, marks(family))
    last = save_sheet(client, th, p3a["id"], TODAY, marks(family, Kofi="absent"))
    assert sent.call_count == 2, "resaving or re-marking absent sends nothing new"
    assert again["notices_sent"] == 0 and last["notices_sent"] == 0
    assert _line(last, family["Kofi"])["guardian_notified_at"] == stamped
    trail = thread(client, th, "att_registers", first["id"])
    assert trail.count("Absence notice emailed") == 1


def test_no_address_is_noted_once_and_a_later_guardian_is_emailed(
    client, manager, teacher, p3a, family, sent
):
    th = teacher["headers"]
    sheet = save_sheet(client, th, p3a["id"], TODAY, marks(family, Ama="absent"))
    assert sent.call_count == 0
    save_sheet(client, th, p3a["id"], TODAY, marks(family, Ama="absent"), notes="x")
    trail = thread(client, th, "att_registers", sheet["id"])
    assert trail.count("No guardian email address for: Ama Owusu.") == 1

    _guardian(
        client, manager["headers"], family["Ama"]["id"], "Ekow", "ekow@example.com"
    )
    after = save_sheet(client, th, p3a["id"], TODAY, marks(family, Ama="absent"))
    assert [c.args[0] for c in sent.call_args_list] == ["ekow@example.com"]
    assert after["notices_students"] == 1


def test_switched_off_sends_nothing_and_stamps_nothing(
    client, db, school, teacher, p3a, family, sent
):
    _switch(db, school.id, False)
    th = teacher["headers"]
    sheet = save_sheet(client, th, p3a["id"], TODAY, marks(family, Kofi="absent"))
    assert sent.call_count == 0
    assert sheet["absence_notices_enabled"] is False
    assert get_sheet(client, th, p3a["id"], TODAY)["absence_notices_enabled"] is False
    assert (
        db.query(AttLine.guardian_notified_at)
        .filter(AttLine.register_id == sheet["id"])
        .filter(AttLine.guardian_notified_at.isnot(None))
        .count()
        == 0
    )
    trail = thread(client, th, "att_registers", sheet["id"])
    assert "Absence notice" not in trail and "No guardian email" not in trail


def test_the_email_body_escapes_every_value():
    body = notices.absence_email(
        student="<b>Kofi</b>",
        class_name="3A & 3B",
        day_text="Thursday, <15>",
        school='"School"',
        guardians=["<i>Mum</i>"],
    )
    for raw in ("<b>", "<i>", "3A & 3B", "<15>", '"School"'):
        assert raw not in body
    assert "&lt;b&gt;Kofi&lt;/b&gt;" in body and "3A &amp; 3B" in body


def test_company_date_format_is_used(db, school):
    school.date_format = "DD/MM/YYYY"
    db.commit()
    from datetime import date

    assert notices._day_text(date(2026, 1, 15), db.get(Company, school.id)) == (
        "Thursday, 15/01/2026"
    )
