"""Website background work: publishing scheduled posts when their time
comes, and deleting what visitors sent once it is past its keep-by date
(``api.v1.website.services``)."""

from app.celery_app import celery
from core.db import SessionLocal


@celery.task(name="app.tasks.website.publish_due_posts")
def publish_due_posts() -> int:
    """Every five minutes from beat: a scheduled post goes public within
    five minutes of its time."""
    from api.v1.website.services.posts import publish_due

    db = SessionLocal()
    try:
        return publish_due(db)
    finally:
        db.close()


@celery.task(name="app.tasks.website.purge_old_submissions")
def purge_old_submissions() -> int:
    """Daily from beat: spam older than 30 days, and every message older
    than the site's own retention when it has set one."""
    from api.v1.website.services.forms import purge_old

    db = SessionLocal()
    try:
        return purge_old(db)
    finally:
        db.close()
