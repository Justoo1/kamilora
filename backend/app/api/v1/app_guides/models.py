from sqlalchemy import Column, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from core.model import BaseModel


class AppUserGuide(BaseModel):
    """A single PDF user guide per (company, app) — replace-on-upload, no
    version history. `app_name` matches the same string every module's
    `require_permission(app_name, ...)` already uses, so one generic set of
    endpoints can serve any module's guide instead of each module growing
    its own copy of this feature.
    """

    __tablename__ = "app_user_guides"

    app_name = Column(String(64), nullable=False, index=True)

    storage_backend = Column(String(32), nullable=True)
    storage_key = Column(String(512), nullable=True)
    file_name = Column(String(255), nullable=True)
    uploaded_at = Column(DateTime(timezone=True), nullable=True)
    uploaded_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    uploaded_by = relationship("User", foreign_keys=[uploaded_by_id])

    __table_args__ = (
        UniqueConstraint(
            "company_id", "app_name", name="uq_app_user_guides_company_app"
        ),
    )

    @property
    def uploaded_by_email(self) -> str | None:
        return self.uploaded_by.email if self.uploaded_by else None

    def __repr__(self):
        return f"<AppUserGuide(app_name={self.app_name})>"
