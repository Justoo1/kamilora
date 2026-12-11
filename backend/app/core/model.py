import uuid

from sqlalchemy import Column, DateTime, ForeignKey, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.declarative import declarative_base

Base = declarative_base()


class CoreModel(Base):
    """Root abstract base — id + timestamps only.

    Used exclusively by the Company model, which IS the tenant root and
    therefore cannot have a company_id pointing back at itself.
    """

    __abstract__ = True

    id = Column(UUID(as_uuid=True), primary_key=True, index=True, default=uuid.uuid4)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class BaseModel(CoreModel):
    """Standard base for every model in the platform.

    Inherits id + timestamps from CoreModel and adds company_id so that
    every record is automatically scoped to a company — no model can forget it.

    Do NOT use this for the Company model itself (use CoreModel there).
    """

    __abstract__ = True

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )


# import models to ensure they are registered with SQLAlchemy
