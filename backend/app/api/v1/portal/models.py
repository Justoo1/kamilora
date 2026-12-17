"""Portal tables (``portal_*``).

``portal_announcements``              a message from the school to families,
                                      draft → published (→ withdrawn).
``portal_announcement_grade_levels``  the grade levels it is for, when its
                                      audience is ``grade_levels``.
``portal_announcement_classes``       the classes it is for, when its
                                      audience is ``classes``.

The family accounts themselves are ``users`` rows (``portal_kind``).
"""

import enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.db import register_constraint_message
from core.model import Base, BaseModel

TITLE_LEN = 200
REASON_LEN = 500


class Audience(str, enum.Enum):
    school = "school"
    grade_levels = "grade_levels"
    classes = "classes"


class AnnouncementStatus(str, enum.Enum):
    draft = "draft"
    published = "published"
    withdrawn = "withdrawn"


announcement_grade_levels = Table(
    "portal_announcement_grade_levels",
    Base.metadata,
    Column(
        "announcement_id",
        UUID(as_uuid=True),
        ForeignKey("portal_announcements.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "grade_level_id",
        UUID(as_uuid=True),
        ForeignKey("sch_grade_levels.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

announcement_classes = Table(
    "portal_announcement_classes",
    Base.metadata,
    Column(
        "announcement_id",
        UUID(as_uuid=True),
        ForeignKey("portal_announcements.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "class_id",
        UUID(as_uuid=True),
        ForeignKey("sch_classes.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Index("ix_portal_announcement_classes_class", "class_id"),
)


class PortalAnnouncement(Chattered, BaseModel):
    """A message from the school to its families. Published, it shows in the
    portal at once and is emailed once (``emailed_at``) to the guardians and
    students it is for, when the ``portal_announcements`` email kind is on.
    Only a draft can be edited; a published one can be pinned or withdrawn
    (with a reason), and a withdrawn one goes back to draft."""

    __tablename__ = "portal_announcements"
    __chatter_model__ = "portal_announcements"
    # Status and audience are not tracked here: field tracking would show their
    # codes, and each status change already writes its own note (with the
    # reason, for a withdrawal). services/announcements.py notes both by label.
    __chatter_track__ = {
        "title": "Title",
        "for_guardians": "For guardians",
        "for_students": "For students",
        "pinned": "Pinned",
    }

    title = Column(String(TITLE_LEN), nullable=False)
    #: Rich text, cleaned with nh3 on save (website/sanitize.py).
    body = Column(Text, nullable=False, default="", server_default="")
    audience = Column(
        Enum(Audience, name="portal_audience", native_enum=True),
        nullable=False,
        default=Audience.school,
        server_default=Audience.school.value,
    )
    for_guardians = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    for_students = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    pinned = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    status = Column(
        Enum(AnnouncementStatus, name="portal_announcement_status", native_enum=True),
        nullable=False,
        default=AnnouncementStatus.draft,
        server_default=AnnouncementStatus.draft.value,
    )
    author_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_at = Column(DateTime(timezone=True), nullable=True)
    published_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    withdrawn_at = Column(DateTime(timezone=True), nullable=True)
    withdrawn_reason = Column(String(REASON_LEN), nullable=True)
    #: When it was emailed, and to how many addresses: never twice.
    emailed_at = Column(DateTime(timezone=True), nullable=True)
    emailed_count = Column(Integer, nullable=True)

    author = relationship("User", foreign_keys=[author_id], lazy="joined")
    published_by = relationship("User", foreign_keys=[published_by_id], lazy="joined")
    grade_levels = relationship(
        "SchGradeLevel",
        secondary=announcement_grade_levels,
        order_by="SchGradeLevel.sequence",
        lazy="selectin",
    )
    classes = relationship(
        "SchClass",
        secondary=announcement_classes,
        order_by="SchClass.name",
        lazy="selectin",
    )

    __table_args__ = (
        CheckConstraint(
            "for_guardians OR for_students", name="ck_portal_announcements_readers"
        ),
        Index("ix_portal_announcements_company_status", "company_id", "status"),
    )


register_chatter_model(
    PortalAnnouncement, app_name="portal", title_field="title", label="Announcement"
)
register_constraint_message(
    "ck_portal_announcements_readers",
    "Choose who the announcement is for: guardians, students or both.",
)
