"""School background work: generating a term's timetable.

Routed to its own queue, ``timetable`` (``app/celery_app.py``), consumed by
the ``celery-worker-timetable`` container: a run keeps the solver busy for up
to five minutes and needs more memory than the default worker's children
have to spare.
"""

from uuid import UUID

from app.celery_app import celery
from core.db import SessionLocal

#: The longest run a school can ask for is 300 s; the solver stops itself
#: then. This is the backstop for a solver that doesn't.
HARD_LIMIT = 300 + 120


@celery.task(name="school.generate_timetable", time_limit=HARD_LIMIT, acks_late=False)
def generate_timetable(run_id: str) -> None:
    """Solve a queued timetable run (``school.services.timetable_generate``)."""
    from api.v1.school.services.timetable_generate import execute

    db = SessionLocal()
    try:
        execute(db, UUID(run_id))
    finally:
        db.close()
