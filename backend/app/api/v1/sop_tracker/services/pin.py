"""PIN verification helper for SOP submit/approve transitions.

Returns None on success. Raises FastAPI HTTPExceptions otherwise:
- 412 if the user has no PIN set
- 401 if the PIN is wrong
"""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from api.v1.users.models import User
from core.security import verify_pin


def verify_user_pin(db: Session, user_id: UUID, plain_pin: str) -> None:
    user = db.query(User).filter(User.id == user_id).first()
    if user is None or not user.validation_pin:
        raise HTTPException(
            status_code=412,
            detail="User has no signature PIN set",
        )
    if not verify_pin(plain_pin, user.validation_pin):
        raise HTTPException(
            status_code=401,
            detail="Invalid signature PIN",
        )
