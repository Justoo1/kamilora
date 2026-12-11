"""PDF generation for signed training documents (21 CFR Part 11).

The PDF is the tamper-evident audit artifact: generated once, at approval time,
from the data AS SIGNED, then checksummed and stored on the immutable history row.
Rendered through the shared Jinja2 + WeasyPrint report engine (core.report_engine),
the same one every other report module (sop_tracker, accounting, facility, sales)
uses — so these documents pick up the tenant's configured brand color and date
format instead of a hardcoded look.
"""

from core.report_engine import fetch_logo_as_base64, render_pdf


def _company_ctx(company) -> dict:
    """Build the template's `company` context from an already-loaded Company row."""
    if not company:
        return {
            "name": "Company",
            "address": "",
            "tax_id": None,
            "logo_b64": None,
            "primary_color": "#ef5425",
            "date_format": "MM/DD/YYYY",
        }
    address_parts = filter(
        None,
        [
            getattr(company, "address_line1", None),
            getattr(company, "city", None),
            getattr(company, "state", None),
            getattr(company, "postal_code", None),
            getattr(company, "country", None),
        ],
    )
    return {
        "name": company.company_name or "Company",
        "address": ", ".join(address_parts),
        "tax_id": company.tax_id,
        "logo_b64": fetch_logo_as_base64(company.logo),
        "primary_color": company.primary_color or "#ef5425",
        "date_format": company.date_format or "MM/DD/YYYY",
        # Dates print in the company's time zone (core/report_engine.py).
        "timezone": company.timezone,
    }


def _make_name_of(user_names: dict):
    def name_of(user):
        if not user:
            return ""
        return user_names.get(user.id) or (user.email or "")

    return name_of


# Document types whose PDF prints separate Perform/Train approver rows.
# Hands-on also signs on both tracks, but its PDF shows just "Prepared by" and
# one "Approved by" (the Perform approver) — the Train row is hidden for now at
# management's request (2026-10-26), matching the Training Sessions PDF.
_DUAL_TRACK_DOCUMENT_TYPES = {"curriculum"}


def _signatures_ctx(signable, emp_name: str, name_of, document_type: str) -> list[dict]:
    """Build the shared "Prepared by / Approved by" signature rows.

    Curriculum prints two independent approver signatures (Perform and
    Train); every other document type has just the one combined approver.
    `document_type` is passed explicitly (rather than read off `signable`)
    because the unsigned live-preview `signable` stub doesn't carry it.
    """
    dual_track = document_type in _DUAL_TRACK_DOCUMENT_TYPES

    rows = [
        {
            "label": "Prepared by:",
            "name": name_of(signable.employee_signed_by) or emp_name,
            "signature": signable.employee_signature,
            "id": getattr(signable, "employee_signature_uuid", None),
            "reason": "I am the author of this document",
            "date": signable.employee_signed_date,
        },
        {
            "label": "Approved by (Perform):" if dual_track else "Approved by:",
            "name": name_of(signable.approver),
            "signature": signable.approver_signature,
            "id": getattr(signable, "approver_signature_uuid", None),
            "reason": "I approve this document",
            "date": signable.approver_signed_date,
        },
    ]
    if dual_track:
        rows.append(
            {
                "label": "Approved by (Train):",
                "name": name_of(getattr(signable, "approver_train", None)),
                "signature": getattr(signable, "approver_train_signature", None),
                "id": getattr(signable, "approver_train_signature_uuid", None),
                "reason": "I approve this document",
                "date": getattr(signable, "approver_train_signed_date", None),
            }
        )
    return rows


def render_handson_pdf(
    *,
    employee,
    records,
    signable,
    version_number: int,
    generated_at,
    company=None,
    user_names: dict | None = None,
) -> bytes:
    """Render the per-employee hands-on training competency report to PDF bytes."""
    name_of = _make_name_of(user_names or {})
    emp_name = f"{employee.first_name} {employee.last_name}"
    ctx = {
        "company": _company_ctx(company),
        "report": {
            "title": emp_name,
            "subtitle": "Hands-On Training",
            "print_date": generated_at,
        },
        "records": records,
        "name_of": name_of,
        "signatures": _signatures_ctx(signable, emp_name, name_of, "handson"),
    }
    return render_pdf("hr/handson.html", ctx)


def render_session_pdf(
    *,
    employee,
    sessions,
    signable,
    version_number: int,
    generated_at,
    company=None,
    user_names: dict | None = None,
) -> bytes:
    """Render the per-employee "Training Sessions Attended" report to PDF bytes."""
    name_of = _make_name_of(user_names or {})
    emp_name = f"{employee.first_name} {employee.last_name}"
    ctx = {
        "company": _company_ctx(company),
        "report": {
            "title": emp_name,
            "subtitle": "Training Sessions Attended",
            "print_date": generated_at,
        },
        "sessions": sessions,
        "name_of": name_of,
        "signatures": _signatures_ctx(signable, emp_name, name_of, "session"),
    }
    return render_pdf("hr/sessions.html", ctx)


def render_cv_pdf(
    *,
    employee,
    cv,
    signable,
    version_number: int,
    generated_at,
    company=None,
    user_names: dict | None = None,
) -> bytes:
    """Render the per-employee Curriculum Vitae report to PDF bytes."""
    name_of = _make_name_of(user_names or {})
    emp_name = f"{employee.first_name} {employee.last_name}"
    ctx = {
        "company": _company_ctx(company),
        "report": {
            "title": emp_name,
            "subtitle": "Curriculum Vitae",
            "print_date": generated_at,
        },
        "cv": cv,
        "professional_summary": employee.notes,
        "signatures": _signatures_ctx(signable, emp_name, name_of, "cv"),
    }
    return render_pdf("hr/cv.html", ctx)


def render_curriculum_pdf(
    *,
    employee,
    records,
    signable,
    version_number: int,
    generated_at,
    company=None,
    user_names: dict | None = None,
) -> bytes:
    """Render the per-employee curriculum competency report to PDF bytes."""
    name_of = _make_name_of(user_names or {})
    emp_name = f"{employee.first_name} {employee.last_name}"
    ctx = {
        "company": _company_ctx(company),
        "report": {
            "title": emp_name,
            "subtitle": "Curriculum",
            "print_date": generated_at,
        },
        "records": records,
        "name_of": name_of,
        "signatures": _signatures_ctx(signable, emp_name, name_of, "curriculum"),
    }
    return render_pdf("hr/curriculum.html", ctx)


# Printed order and headings of a job title's standard job description.
JOB_DESCRIPTION_SECTION_LABELS = (
    ("job_summary", "Job Summary"),
    ("supervisor_responsibilities", "Supervisor Responsibilities"),
    ("essential_functions", "Essential Functions & Responsibilities"),
    ("required_skills", "Required Skills/Abilities"),
    ("education_experience", "Education and Experience Preferred"),
    ("physical_demands", "Physical Demands"),
    ("work_environment", "Work Environment"),
)
# Printed last on every job description, under the sections or the employee's
# own text: the job title's statement, else the company-wide one.
EQUAL_OPPORTUNITY_LABEL = "Equal Opportunity Statement"


def render_job_description_pdf(
    *,
    employee,
    position,
    job_title,
    job_description,
    signable,
    version_number: int,
    generated_at,
    company=None,
    user_names: dict | None = None,
    from_job_title=None,
    equal_opportunity_statement: str | None = None,
) -> bytes:
    """Render the per-employee Job Description report to PDF bytes.

    ``from_job_title`` is the employee's configured JobTitle when it carries a
    standard job description; its sections then print instead of the
    employee's own ``job_description`` text."""
    name_of = _make_name_of(user_names or {})
    emp_name = f"{employee.first_name} {employee.last_name}"
    ctx = {
        "company": _company_ctx(company),
        "report": {
            "title": emp_name,
            "subtitle": "Job Description",
            "print_date": generated_at,
        },
        "position": position,
        "job_title": job_title,
        "job_description": job_description,
        "sections": (
            [
                (label, getattr(from_job_title, field))
                for field, label in JOB_DESCRIPTION_SECTION_LABELS
                if getattr(from_job_title, field)
            ]
            if from_job_title is not None
            else None
        ),
        "equal_opportunity_label": EQUAL_OPPORTUNITY_LABEL,
        "equal_opportunity_statement": equal_opportunity_statement,
        "signatures": _signatures_ctx(signable, emp_name, name_of, "job_description"),
    }
    return render_pdf("hr/job_description.html", ctx)


def render_sop_pdf(
    *,
    employee,
    readings,
    signable,
    version_number: int,
    generated_at,
    company=None,
    user_names: dict | None = None,
) -> bytes:
    """Render the per-employee SOP Reading report to PDF bytes."""
    name_of = _make_name_of(user_names or {})
    emp_name = f"{employee.first_name} {employee.last_name}"
    ctx = {
        "company": _company_ctx(company),
        "report": {
            "title": emp_name,
            "subtitle": "SOP Reading Record",
            "print_date": generated_at,
        },
        "readings": readings,
        "signatures": _signatures_ctx(signable, emp_name, name_of, "sop"),
    }
    return render_pdf("hr/sop_reading.html", ctx)
