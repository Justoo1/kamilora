from datetime import UTC, datetime, timedelta

from sqlalchemy import or_

from api.v1.auth.models import LoginChallenge, RefreshToken, TrustedDevice
from app.celery_app import celery
from core.db import get_db


@celery.task(name="app.tasks.cleanup_expired_tokens")
def cleanup_expired_tokens():
    """Purge expired refresh tokens from the database."""
    db = next(get_db())
    try:
        deleted = (
            db.query(RefreshToken)
            .filter(RefreshToken.expires_at < datetime.now(UTC))
            .delete()
        )
        challenges = (
            db.query(LoginChallenge)
            .filter(LoginChallenge.expires_at < datetime.now(UTC))
            .delete()
        )
        now = datetime.now(UTC)
        devices = (
            db.query(TrustedDevice)
            .filter(
                or_(
                    TrustedDevice.expires_at < now,
                    TrustedDevice.revoked_at < now - timedelta(days=30),
                )
            )
            .delete(synchronize_session=False)
        )
        db.commit()
        print(f"[Cleanup] Deleted {deleted} expired refresh tokens")
        print(f"[Cleanup] Deleted {devices} expired/revoked trusted devices")
        print(f"[Cleanup] Deleted {challenges} expired login challenges")
    finally:
        db.close()
