import enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from core.model import CoreModel


class SequenceImplementation(str, enum.Enum):
    standard = "standard"
    no_gap = "no_gap"


class SequenceRestartPeriod(str, enum.Enum):
    """How often a sequence's counter restarts at 1 on its own.

    ``false`` is the plain running counter every sequence had before this
    existed. The other three delegate to per-period ``SequenceDateRange``
    child rows (see ``_find_or_create_date_range`` in ``services.py``),
    generalising what used to be the ``use_date_range`` boolean — which only
    ever meant "yearly" — into a caller-chosen granularity.
    """

    false = "false"
    daily = "daily"
    monthly = "monthly"
    yearly = "yearly"


class Sequence(CoreModel):
    """Persistent sequence counter — one row per company/code.

    Can use a native Postgres SEQUENCE (standard) for gap-tolerant high-concurrency
    numbering, or a row-locked counter (no_gap) for audit-safe, gap-free numbering.
    Optionally delegates to per-period child rows when restart_number != false.
    """

    __tablename__ = "sequences"

    name = Column(String(200), nullable=False)
    code = Column(String(50), nullable=True, index=True)
    implementation = Column(
        Enum(
            SequenceImplementation,
            name="sequence_implementation_enum",
            native_enum=True,
        ),
        nullable=False,
        default=SequenceImplementation.standard,
    )
    active = Column(Boolean, nullable=False, default=True)
    prefix = Column(String(100), nullable=False, default="")
    suffix = Column(String(100), nullable=False, default="")
    number_next = Column(Integer, nullable=False, default=1)
    number_increment = Column(Integer, nullable=False, default=1)
    padding = Column(Integer, nullable=False, default=0)
    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    restart_number = Column(
        Enum(
            SequenceRestartPeriod,
            name="sequence_restart_period_enum",
            native_enum=True,
        ),
        nullable=False,
        default=SequenceRestartPeriod.false,
    )
    db_sequence_name = Column(String(63), nullable=True)

    date_ranges = relationship(
        "SequenceDateRange",
        back_populates="sequence",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint(
            "number_increment != 0", name="ck_sequences_number_increment_nonzero"
        ),
        Index("ix_sequences_code_company", "code", "company_id"),
    )


class SequenceDateRange(CoreModel):
    """Per-period number counter for a sequence whose restart_number != false.

    Allows per-day/month/year (or arbitrary date-range) numbering scopes —
    auto-created on first draw into a new range, spanning the whole period
    (day/month/calendar year) containing the target date by default, clipped
    to avoid overlapping existing adjacent ranges.
    """

    __tablename__ = "sequence_date_ranges"

    date_from = Column(Date, nullable=False)
    date_to = Column(Date, nullable=False)
    sequence_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sequences.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    number_next = Column(Integer, nullable=False, default=1)
    db_sequence_name = Column(String(63), nullable=True)

    sequence = relationship("Sequence", back_populates="date_ranges")

    __table_args__ = (
        UniqueConstraint(
            "sequence_id",
            "date_from",
            "date_to",
            name="uq_sequence_date_ranges_range",
        ),
        CheckConstraint("date_from <= date_to", name="ck_sequence_date_ranges_order"),
    )
