"""Which emails the platform sends: Settings → Technical → Email Configuration.

Every email names its kind (``category``). Sign-in emails (activation,
password reset, sign-in and verification codes) and emails a user writes and
sends themselves (a quotation to a customer) always go — there is no switch for
them. Every other kind is a notification, and an administrator switches each
one on or off per company (``EmailNotificationSetting``, one row per kind they
have changed). A kind with no row follows this stack's
``EMAIL_NOTIFICATIONS_DEFAULT`` (off unless the environment says otherwise).

The check runs where the email is sent — ``tasks.email.send_email_task`` for
everything queued, and the two senders that call ``send_email`` directly
(Synapse reminders, Study Radar notifications) — so a module cannot send a
notification the administrator turned off. ``tests/core/test_email_settings.py``
fails when a sender does not name its kind.
"""

import logging
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from core.config import config

_log = logging.getLogger(__name__)

# Always sent; never on the settings page.
AUTH = "auth"
COMPOSED = "composed"
# From the people who run the server to a school (its trial, its bill, its
# account being switched off): Phase 15.
PLATFORM = "platform"
ALWAYS_SENT = frozenset({AUTH, COMPOSED, PLATFORM})
# Still sent when the school's account is switched off or closed.
SENT_WHEN_OFF = frozenset({AUTH, PLATFORM})


@dataclass(frozen=True)
class EmailKind:
    key: str
    area: str
    label: str
    description: str


SYNAPSE_REMINDERS = "synapse_reminders"
CALENDAR_INVITATIONS = "calendar_invitations"
CALENDAR_REMINDERS = "calendar_reminders"
SOP_TRACKER = "sop_tracker"
HR_SIGNOFF = "hr_signoff"
ORG_CHART = "org_chart"
FACILITY_RESERVATION_REMINDERS = "facility_reservation_reminders"
FACILITY_SCHEDULE_ALERTS = "facility_schedule_alerts"
ENVIRONMENTAL_ALARMS = "environmental_alarms"
VETERINARY = "veterinary"
INVENTORY_EXPIRY = "inventory_expiry"
STUDY_RADAR = "study_radar"
TEST_MANAGEMENT_DUE = "test_management_due"
AI_DAILY_DIGEST = "ai_daily_digest"
ATTENDANCE_ABSENCE_NOTICES = "attendance_absence_notices"
ATTENDANCE_SKIPPED_LESSONS = "attendance_skipped_lessons"
EXAMS_REPORT_CARDS = "exams_report_cards"
FEES_BILLS = "fees_bills"
FEES_RECEIPTS = "fees_receipts"
FEES_REMINDERS = "fees_reminders"
PAYROLL_PAYSLIPS = "payroll_payslips"
WEBSITE_FORM_SUBMISSIONS = "website_form_submissions"
ADMISSIONS_APPLICANT_UPDATES = "admissions_applicant_updates"
ADMISSIONS_NEW_APPLICATION = "admissions_new_application"
PORTAL_ANNOUNCEMENTS = "portal_announcements"

# The page lists them in this order.
KINDS: tuple[EmailKind, ...] = (
    EmailKind(
        SYNAPSE_REMINDERS,
        "Synapse",
        "Unread message reminders",
        "Emails a chat member about a message they haven't read or answered "
        "within the delay set on Settings → Technical → Synapse.",
    ),
    EmailKind(
        CALENDAR_INVITATIONS,
        "Calendar",
        "Invitations and cancellations",
        "Emails attendees when they're invited to an event or it's cancelled.",
    ),
    EmailKind(
        CALENDAR_REMINDERS,
        "Calendar",
        "Event reminders",
        "Sends the email reminders set on an event.",
    ),
    EmailKind(
        SOP_TRACKER,
        "Procedures",
        "Reading reminders and document notices",
        "Reminds people about SOP readings coming due, and tells owners when a "
        "document is archived or an unarchive is requested, approved or rejected.",
    ),
    EmailKind(
        HR_SIGNOFF,
        "Employees",
        "Signed documents awaiting approval",
        "Tells a manager an employee has signed a document for them to approve, "
        "or administrators when it can't be approved.",
    ),
    EmailKind(
        ORG_CHART,
        "Employees",
        "Org chart needs re-signing",
        "Tells org chart signers when a change to the reporting structure means "
        "the chart must be signed again (Employees and Consultant Management).",
    ),
    EmailKind(
        FACILITY_RESERVATION_REMINDERS,
        "Facility",
        "Upcoming reservation reminders",
        "Emails the customer a day before a confirmed reservation checks in.",
    ),
    EmailKind(
        FACILITY_SCHEDULE_ALERTS,
        "Facility",
        "Over-scheduling alerts",
        "Tells a manager when someone is scheduled for more hours than allowed.",
    ),
    EmailKind(
        ENVIRONMENTAL_ALARMS,
        "Environmental Monitoring",
        "Alarm emails and digests",
        "Emails the people set up on a threshold when a reading goes out of "
        "range, and the hourly digest. Alarms still show in the app when off.",
    ),
    EmailKind(
        VETERINARY,
        "Veterinary Care",
        "Case, treatment and welfare notices",
        "Tells veterinary staff and Study Directors about cases, treatments, "
        "rounds and welfare concerns.",
    ),
    EmailKind(
        INVENTORY_EXPIRY,
        "Inventory",
        "Expiring batch digest",
        "Emails inventory staff about batches expiring soon or already expired.",
    ),
    EmailKind(
        STUDY_RADAR,
        "Projects",
        "Study notifications",
        "Tells study teams about milestones and other study events they subscribe to.",
    ),
    EmailKind(
        TEST_MANAGEMENT_DUE,
        "Test System Management",
        "Due-soon digest",
        "Emails Vaccination Managers about animal health records coming due or "
        "overdue.",
    ),
    EmailKind(
        AI_DAILY_DIGEST,
        "AI Assistant",
        "Morning digest",
        'Emails people who switched on "Email me this each morning" in the AI '
        "Assistant a count of what needs their attention that day.",
    ),
    EmailKind(
        ATTENDANCE_ABSENCE_NOTICES,
        "Attendance",
        "Absence notices to guardians",
        "Emails the guardians of a student marked absent when that day's "
        "register is saved (once per absence; registers entered for an earlier "
        "day send nothing).",
    ),
    EmailKind(
        ATTENDANCE_SKIPPED_LESSONS,
        "Attendance",
        "Skipped lessons to guardians",
        "Emails the guardians of a student who was at school that day but is "
        "marked absent from a lesson when today's lesson register is saved "
        "(once per lesson).",
    ),
    EmailKind(
        EXAMS_REPORT_CARDS,
        "Exams",
        "Report cards to guardians",
        "Emails each student's report card (PDF) to their guardians when a "
        "class's term reports are published (once per report).",
    ),
    EmailKind(
        FEES_BILLS,
        "Fees",
        "Bills to guardians",
        "Emails each fee bill (PDF) to the student's guardians when it is "
        "posted (once per bill).",
    ),
    EmailKind(
        FEES_RECEIPTS,
        "Fees",
        "Receipts to guardians",
        "Emails the receipt (PDF) to the student's guardians when a fee "
        "payment is recorded (once per receipt).",
    ),
    EmailKind(
        FEES_REMINDERS,
        "Fees",
        "Fee reminders",
        "Emails guardians a list of a student's overdue bills: sent from the "
        "outstanding fees report, and daily on the schedule set in Fees "
        "settings (at most the number of reminders set there per bill).",
    ),
    EmailKind(
        PAYROLL_PAYSLIPS,
        "Payroll",
        "Payslips to employees",
        "Emails each employee their payslip (PDF) at their work email, else "
        "their personal email, when a pay run is posted (once per payslip).",
    ),
    EmailKind(
        WEBSITE_FORM_SUBMISSIONS,
        "Website",
        "Messages sent through the website",
        "Emails the addresses listed on a website form each time a visitor "
        "sends it (nothing is sent for a message filed as spam).",
    ),
    EmailKind(
        ADMISSIONS_APPLICANT_UPDATES,
        "Admissions",
        "Updates to applicants",
        "Emails the family their application reference and a private link "
        "to its status when they apply, and again when a place is offered, "
        "the child is put on the waiting list, declined or enrolled.",
    ),
    EmailKind(
        ADMISSIONS_NEW_APPLICATION,
        "Admissions",
        "New applications to the office",
        "Emails the addresses listed in the admissions settings each time "
        "an application comes in through the website.",
    ),
    EmailKind(
        PORTAL_ANNOUNCEMENTS,
        "Portal",
        "School announcements to families",
        "Emails an announcement to the guardians (and students with an "
        "address) it is meant for, once, when it is published in the portal.",
    ),
)
KINDS_BY_KEY = {k.key: k for k in KINDS}


def default_enabled() -> bool:
    return config.EMAIL_NOTIFICATIONS_DEFAULT


def stored_settings(db: Session, company_id: UUID) -> dict[str, bool]:
    """The kinds this company's administrators have switched, kind → on."""
    from api.v1.company.models import EmailNotificationSetting

    rows = (
        db.query(EmailNotificationSetting.category, EmailNotificationSetting.enabled)
        .filter(EmailNotificationSetting.company_id == company_id)
        .all()
    )
    return {category: enabled for category, enabled in rows}


def email_enabled(
    category: str | None, company_id: UUID | str | None, *, db: Session | None = None
) -> bool:
    """Whether an email of ``category`` may go to someone in ``company_id``.

    No category is a message queued before kinds existed (or by a caller the
    guard test has yet to catch): it is sent, as it would have been. A school
    whose account is switched off or closed (Phase 15) gets only sign-in and
    platform emails."""
    known = category is None or category in ALWAYS_SENT or category in KINDS_BY_KEY
    if not known:
        _log.warning("email: unknown kind %r, following the default", category)
    if company_id is None:
        return category is None or category in ALWAYS_SENT or default_enabled()
    company_uuid = company_id if isinstance(company_id, UUID) else UUID(str(company_id))

    def look_up(session: Session) -> bool:
        if category not in SENT_WHEN_OFF and _school_shut(session, company_uuid):
            return False
        if category is None or category in ALWAYS_SENT:
            return True
        if category not in KINDS_BY_KEY:
            return default_enabled()
        stored = stored_settings(session, company_uuid)
        return stored.get(category, default_enabled())

    if db is not None:
        return look_up(db)
    from core.db import SessionLocal

    session = SessionLocal()
    try:
        return look_up(session)
    finally:
        session.close()


def _school_shut(db: Session, company_id: UUID) -> bool:
    from api.v1.tenants.accounts import school_shut

    return school_shut(db, company_id)
