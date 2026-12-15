"""The score sheets a device keeps for working with no connection: the term
in progress, for the class subjects the caller may enter scores on (and,
with ``scope="mine"``, only in the classes that are theirs)."""

from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.school.models import SchClass, SchClassSubject, SchSubject, SchTerm
from api.v1.school.services.common import current_year
from api.v1.school.services.offline import Scope, offline_classes

from ..schemas import Ref, Sheet
from . import common
from .common import Caller
from .sheet import build_sheet


class ExamsBundle(BaseModel):
    generated_at: datetime
    #: The term in progress today; None between terms (no sheets then).
    term: Ref | None = None
    sheets: list[Sheet] = Field(default_factory=list)


def exams_bundle(
    db: Session, *, company_id: UUID, caller: Caller, scope: Scope
) -> ExamsBundle:
    bundle = ExamsBundle(generated_at=datetime.now(UTC))
    year = current_year(db, company_id)
    if year is None:
        return bundle
    day = common.company_today(db, company_id)
    term = (
        db.query(SchTerm)
        .filter(
            SchTerm.academic_year_id == year.id,
            SchTerm.start_date <= day,
            SchTerm.end_date >= day,
        )
        .first()
    )
    if term is None:
        return bundle
    bundle.term = Ref(id=term.id, name=term.name)
    classes, _ = offline_classes(db, company_id, caller.user_id, scope)
    if not classes:
        return bundle
    class_subjects = (
        db.query(SchClassSubject)
        .join(SchClass, SchClass.id == SchClassSubject.class_id)
        .join(SchSubject, SchSubject.id == SchClassSubject.subject_id)
        .filter(SchClassSubject.class_id.in_([c.id for c in classes]))
        .order_by(func.lower(SchClass.name), func.lower(SchSubject.name))
        .all()
    )
    for cs in class_subjects:
        if not caller.can_score(cs):
            continue
        bundle.sheets.append(
            build_sheet(db, cs, term, company_id=company_id, caller=caller)
        )
    return bundle
