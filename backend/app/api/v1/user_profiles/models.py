from sqlalchemy import (
    Column,
    ForeignKey,
    String,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from core.model import BaseModel


class UserProfile(BaseModel):
    __tablename__ = "user_profiles"

    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    full_name = Column(String(200), nullable=True)
    picture = Column(String(2048), nullable=True)

    # relationship back to User
    user = relationship("User", back_populates="profile")

    def __repr__(self):
        return f"<UserProfile(full_name={self.full_name})>"
