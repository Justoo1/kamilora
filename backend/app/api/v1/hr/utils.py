import base64
import binascii
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

# Accepted e-signature payloads: a canvas-captured PNG/JPEG as a base64 data URL.
_ALLOWED_SIGNATURE_PREFIXES = (
    "data:image/png;base64,",
    "data:image/jpeg;base64,",
)
_MAX_SIGNATURE_BYTES = 256 * 1024  # 256 KB decoded


def validate_signature_data_url(value: str) -> None:
    """Reject anything that is not a small base64 PNG/JPEG data URL.

    Signatures are stored as text in the DB (they travel with the immutable
    audit snapshot), so we bound both the format and the decoded size.
    """
    if not isinstance(value, str) or not value.startswith(_ALLOWED_SIGNATURE_PREFIXES):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Signature must be a base64-encoded PNG or JPEG data URL",
        )
    b64 = value.split(",", 1)[1] if "," in value else ""
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Signature payload is not valid base64",
        ) from exc
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Signature payload is empty",
        )
    if len(raw) > _MAX_SIGNATURE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Signature image exceeds the maximum allowed size",
        )


def generate_employee_number(db: Session, *, company_id: UUID) -> str:
    # Transaction-level advisory lock per company — prevents two concurrent
    # requests from reading the same MAX and generating a duplicate number.
    # Lock key is deterministic: UUID int mod 2^63 fits in PostgreSQL bigint.
    lock_key = company_id.int % (2**63)
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_key})

    next_n = db.execute(
        text(
            "SELECT COALESCE(MAX(CAST(SUBSTRING(employee_number FROM 5) AS INTEGER)), 0) + 1"
            " FROM employees"
            " WHERE company_id = :cid"
            " AND employee_number ~ '^EMP-[0-9]+$'"
        ),
        {"cid": str(company_id)},
    ).scalar()

    return f"EMP-{next_n:04d}"
