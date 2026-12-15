"""What School supplies to a school's public site.

Registered with the website's block-source registry (``website/sources.py``),
the one website module another app may import. What these return is public:
dates and the school's own description of itself, never a person.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.website.sources import register_block_source
from core.validators import company_today

from .models import SchAcademicYear, SchSettings
from .services.common import closures_between, current_year


def _year_to_show(db: Session, company_id: UUID) -> SchAcademicYear | None:
    """The current year; failing that the one today falls in, then the next
    one to start, then the latest."""
    year = current_year(db, company_id)
    if year is not None:
        return year
    today = company_today(db, company_id)
    years = (
        db.query(SchAcademicYear)
        .filter(SchAcademicYear.company_id == company_id)
        .order_by(SchAcademicYear.start_date)
        .all()
    )
    if not years:
        return None
    running = [y for y in years if y.start_date <= today <= y.end_date]
    coming = [y for y in years if y.start_date > today]
    return (running or coming or years[-1:])[0]


def term_dates(db: Session, company_id: UUID) -> dict:
    year = _year_to_show(db, company_id)
    if year is None:
        return {"year": None, "terms": [], "closures": []}
    closures = closures_between(db, company_id, year.start_date, year.end_date)
    return {
        "year": year.name,
        "terms": [
            {
                "name": term.name,
                "start_date": term.start_date.isoformat(),
                "end_date": term.end_date.isoformat(),
            }
            for term in year.terms
        ],
        "closures": [
            {
                "name": closure.name,
                "start_date": closure.start_date.isoformat(),
                "end_date": closure.end_date.isoformat(),
            }
            for closure in closures
        ],
    }


def profile(db: Session, company_id: UUID) -> dict:
    settings = (
        db.query(SchSettings).filter(SchSettings.company_id == company_id).first()
    )
    if settings is None:
        return {}
    return {
        "motto": settings.motto,
        "established_year": settings.established_year,
        "school_type": settings.school_type,
    }


register_block_source(
    "school.term_dates",
    label="Term dates",
    description="This year's terms, holidays and breaks, from School.",
    app="school",
    fetch=term_dates,
)
register_block_source(
    "school.profile",
    label="School profile",
    description="The school's motto and founding year.",
    app="school",
    fetch=profile,
    hidden=True,
)
