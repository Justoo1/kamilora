import os

from fastapi import Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.users.models import User


def get_client_ip(request: Request) -> str:
    """Extract real client IP, respecting X-Forwarded-For and TRUSTED_PROXY_COUNT."""
    from .config import config

    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        ips = [ip.strip() for ip in forwarded.split(",")]
        index = max(0, len(ips) - config.TRUSTED_PROXY_COUNT - 1)
        return ips[index]
    if request.client:
        return request.client.host
    return "unknown"


def find_user_by_email(db: Session, email: str | None) -> User | None:
    """The account an email signs in as, ignoring case and outer spaces.

    Emails are stored as typed (so a name-style address like
    ``KamiloraSOPValU1@...`` displays as given) but matched case-insensitively:
    a mailbox address is one account however it is capitalised. Should two
    older accounts differ only by case, the exact-case one wins, so nobody
    who signed in before is moved to a different account.
    """
    email = (email or "").strip()
    if not email:
        return None
    return (
        db.query(User)
        .filter(func.lower(User.email) == email.lower())
        .order_by((User.email == email).desc())
        .first()
    )


def check_user_exist(
    email: str,
    db: Session,
) -> bool:
    """Check if a user with the given email exists, ignoring case."""
    return find_user_by_email(db, email) is not None


def upload_file(file_data: bytes, filename: str, path: str) -> str:
    file_path = os.path.join(path, filename)
    with open(file_path, "wb") as f:
        f.write(file_data)
    return file_path


def delete_file(file_path: str):
    if os.path.exists(file_path):
        os.remove(file_path)


def bulk_create(db: Session, model, data_list: list):
    """Bulk create records in the database."""
    objects = [model(**data) for data in data_list]
    db.bulk_save_objects(objects)
    db.commit()


def bulk_delete(db: Session, model):
    """Bulk delete records from the database based on filter conditions."""
    db.query(model).delete(synchronize_session=False)
    db.commit()
