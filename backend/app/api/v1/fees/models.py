"""Fees — ORM models (tables ``fee_*``).

EduTrac (and what changed):

- ``feeTypes`` → ``FeeItem``: a fee item books to one income account, so
  every bill line lands in the right place in the ledger.
- ``feeStructures`` → ``FeeStructure`` (academic year × grade level, optionally
  a programme) with ``FeeStructureLine``: item, amount, which term (blank =
  every term), new students only, optional. EduTrac kept one amount per
  class; here the most specific structure wins (grade + programme over grade
  only), so a school sets fees once per level.
- ``feePayments`` → ``FeeReceipt`` with ``FeeReceiptAllocation``: one receipt
  per payment a person makes, spread over the student's bills, each part an
  accounting payment on that bill's invoice. EduTrac stored a payment against
  a student and a free-text "fee type".
- ``paymentReminders`` → ``FeeReminder``: each reminder emailed, the bills it
  named (``fee_reminder_bills``), manual or automatic.
- New: ``FeeBill`` (a student's bill: an accounting customer invoice to the
  primary guardian; one live term bill per student per term),
  ``FeeStudentOption`` (a student opted into an optional item for a year),
  ``FeeDiscount`` (a scholarship or a staff-child discount) and
  ``FeeSettings``.

Money is accounting's: a bill's lines, totals and balance are its invoice's,
and a payment is accounting's ``Payment``. These tables say whose it is and
why.
"""

import enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Table,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.db import register_constraint_message
from core.model import Base, BaseModel


class DiscountKind(str, enum.Enum):
    percent = "percent"
    fixed = "fixed"


class BillKind(str, enum.Enum):
    """``term``: from a billing run, at most one live per student per term.
    ``extra``: a one-off bill (a lost book, a trip)."""

    term = "term"
    extra = "extra"


class BillStatus(str, enum.Enum):
    """The fees side of a bill's life. Whether a posted bill is paid is its
    invoice's balance, never stored here."""

    draft = "draft"
    posted = "posted"
    cancelled = "cancelled"


class ReceiptStatus(str, enum.Enum):
    posted = "posted"
    void = "void"


class ReminderKind(str, enum.Enum):
    manual = "manual"
    automatic = "automatic"


# ── Configuration ─────────────────────────────────────────────────────────────


class FeeItem(BaseModel):
    """ "Tuition", "Feeding", "Transport": what a bill line charges for, and
    the income account it is booked to."""

    __tablename__ = "fee_items"

    name = Column(String(100), nullable=False)
    income_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    description = Column(String(255), nullable=True)
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    income_account = relationship("Account", lazy="joined")

    __table_args__ = (
        Index("uq_fee_items_name", "company_id", text("lower(name)"), unique=True),
    )


fee_settings_journals = Table(
    "fee_settings_journals",
    Base.metadata,
    Column(
        "settings_id",
        UUID(as_uuid=True),
        ForeignKey("fee_settings.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "journal_id",
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class FeeSettings(BaseModel):
    """One row per company, created on first read. The payment journals are
    the ones a payment may be recorded in (cash, bank, mobile money: each a
    journal the company set up in accounting)."""

    __tablename__ = "fee_settings"

    sales_journal_id = Column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: The default due date of a term bill is the term's first day plus this.
    due_days = Column(Integer, nullable=False, default=14, server_default="14")
    reminders_enabled = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    #: First reminder this many days after a bill's due date.
    reminder_first_after_days = Column(
        Integer, nullable=False, default=7, server_default="7"
    )
    #: Then every this many days.
    reminder_repeat_days = Column(
        Integer, nullable=False, default=14, server_default="14"
    )
    #: At most this many reminders name any one bill.
    reminder_max_count = Column(Integer, nullable=False, default=3, server_default="3")

    sales_journal = relationship("Journal", lazy="joined")
    payment_journals = relationship(
        "Journal", secondary=fee_settings_journals, order_by="Journal.name"
    )

    __table_args__ = (
        UniqueConstraint("company_id", name="uq_fee_settings_company"),
        CheckConstraint(
            "due_days >= 0 AND due_days <= 365", name="ck_fee_settings_due_days"
        ),
        CheckConstraint(
            "reminder_first_after_days >= 0 AND reminder_first_after_days <= 365",
            name="ck_fee_settings_first_after",
        ),
        CheckConstraint(
            "reminder_repeat_days >= 1 AND reminder_repeat_days <= 365",
            name="ck_fee_settings_repeat",
        ),
        CheckConstraint(
            "reminder_max_count >= 1 AND reminder_max_count <= 20",
            name="ck_fee_settings_max_count",
        ),
    )


class FeeStructure(Chattered, BaseModel):
    """What a grade level pays in an academic year, optionally only for one
    programme. When two structures match a class, the one with the class's
    programme wins over the grade-level one."""

    __tablename__ = "fee_structures"
    __chatter_model__ = "fee_structures"
    __chatter_track__ = {"notes": "Notes"}

    academic_year_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_academic_years.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    grade_level_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_grade_levels.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    programme_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_programmes.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    notes = Column(String(255), nullable=True)

    academic_year = relationship("SchAcademicYear", lazy="joined")
    grade_level = relationship("SchGradeLevel", lazy="joined")
    programme = relationship("SchProgramme", lazy="joined")
    lines = relationship(
        "FeeStructureLine",
        back_populates="structure",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="FeeStructureLine.sequence",
    )

    __table_args__ = (
        Index(
            "uq_fee_structures_level",
            "academic_year_id",
            "grade_level_id",
            unique=True,
            postgresql_where=text("programme_id IS NULL"),
        ),
        Index(
            "uq_fee_structures_programme",
            "academic_year_id",
            "grade_level_id",
            "programme_id",
            unique=True,
            postgresql_where=text("programme_id IS NOT NULL"),
        ),
    )

    @property
    def title(self) -> str:
        """ "Primary 3 · General Arts — 2025/26"."""
        level = self.grade_level.name if self.grade_level else ""
        if self.programme is not None:
            level = f"{level} · {self.programme.name}"
        year = self.academic_year.name if self.academic_year else ""
        return f"{level} — {year}".strip(" —")


register_chatter_model(
    FeeStructure, app_name="fees", title_field="title", label="Fee structure"
)


class FeeStructureLine(BaseModel):
    __tablename__ = "fee_structure_lines"

    structure_id = Column(
        UUID(as_uuid=True),
        ForeignKey("fee_structures.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    fee_item_id = Column(
        UUID(as_uuid=True),
        ForeignKey("fee_items.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    amount = Column(Numeric(12, 2), nullable=False)
    #: Blank: billed in every term of the year.
    term_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_terms.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    #: Only for a student with no earlier term bill (an admission fee).
    new_students_only = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    #: Only for students opted in for the year (``FeeStudentOption``).
    is_optional = Column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    sequence = Column(Integer, nullable=False, default=10, server_default="10")

    structure = relationship("FeeStructure", back_populates="lines")
    fee_item = relationship("FeeItem", lazy="joined")
    term = relationship("SchTerm", lazy="joined")

    __table_args__ = (
        CheckConstraint(
            "amount > 0 AND amount <= 9999999999.99",
            name="ck_fee_structure_lines_amount",
        ),
    )


# ── A student's options and discounts ─────────────────────────────────────────


class FeeStudentOption(BaseModel):
    """A student opted into an optional item (transport, feeding, boarding)
    for an academic year."""

    __tablename__ = "fee_student_options"

    student_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_students.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    fee_item_id = Column(
        UUID(as_uuid=True),
        ForeignKey("fee_items.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    academic_year_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_academic_years.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    fee_item = relationship("FeeItem", lazy="joined")
    academic_year = relationship("SchAcademicYear", lazy="joined")

    __table_args__ = (
        UniqueConstraint(
            "student_id",
            "fee_item_id",
            "academic_year_id",
            name="uq_fee_student_options",
        ),
    )


class FeeDiscount(BaseModel):
    """A student's discount or scholarship: a percent or a fixed amount, on
    one fee item or the whole bill, for one academic year or until removed.
    Applied when a bill is made; changing it changes later bills only."""

    __tablename__ = "fee_discounts"

    student_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_students.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(100), nullable=False)
    kind = Column(
        Enum(DiscountKind, name="fee_discount_kind", native_enum=True), nullable=False
    )
    value = Column(Numeric(12, 2), nullable=False)
    #: Blank: the whole bill.
    fee_item_id = Column(
        UUID(as_uuid=True),
        ForeignKey("fee_items.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    #: Blank: every year until removed.
    academic_year_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_academic_years.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    is_active = Column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )

    fee_item = relationship("FeeItem", lazy="joined")
    academic_year = relationship("SchAcademicYear", lazy="joined")

    __table_args__ = (
        CheckConstraint(
            "value > 0 AND value <= 9999999999.99 "
            "AND (kind <> 'percent' OR value <= 100)",
            name="ck_fee_discounts_value",
        ),
    )


# ── Bills ─────────────────────────────────────────────────────────────────────


class FeeBill(Chattered, BaseModel):
    """A student's bill: an accounting customer invoice to their primary
    guardian (``invoice_id``). The invoice holds the lines and the money;
    this row holds whose bill it is, for which term, and its fees state."""

    __tablename__ = "fee_bills"
    __chatter_model__ = "fee_bills"
    __chatter_track__ = {"status": "Status"}

    student_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_students.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    term_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_terms.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    #: The student's class when the bill was made.
    class_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_classes.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    kind = Column(
        Enum(BillKind, name="fee_bill_kind", native_enum=True), nullable=False
    )
    status = Column(
        Enum(BillStatus, name="fee_bill_status", native_enum=True),
        nullable=False,
        default=BillStatus.draft,
        server_default=BillStatus.draft.value,
    )
    invoice_id = Column(
        UUID(as_uuid=True),
        ForeignKey("invoices.id", ondelete="RESTRICT"),
        nullable=False,
    )
    cancel_reason = Column(String(500), nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    #: When the bill was emailed to the guardians; set once.
    emailed_at = Column(DateTime(timezone=True), nullable=True)
    created_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    student = relationship("SchStudent", lazy="joined")
    term = relationship("SchTerm", lazy="joined")
    school_class = relationship("SchClass", lazy="joined")
    invoice = relationship("Invoice", lazy="joined")
    created_by = relationship("User")

    __table_args__ = (
        UniqueConstraint("invoice_id", name="uq_fee_bills_invoice"),
        Index(
            "uq_fee_bills_live_term",
            "student_id",
            "term_id",
            unique=True,
            postgresql_where=text("kind = 'term' AND status <> 'cancelled'"),
        ),
        Index("ix_fee_bills_company_status", "company_id", "status"),
    )

    @property
    def title(self) -> str:
        """ "INV/2026/00012 · Kofi Mensah"."""
        inv = self.invoice
        number = inv.number if inv is not None and inv.number != "/" else "Draft bill"
        who = self.student.full_name if self.student is not None else ""
        return f"{number} · {who}".strip(" ·")


register_chatter_model(FeeBill, app_name="fees", title_field="title", label="Fee bill")


class FeeBillLine(BaseModel):
    """Which fee item one line of a bill's invoice is for, and the line's
    place on the bill. Written whenever Fees makes or edits a bill's lines;
    goes with the invoice line when accounting deletes it."""

    __tablename__ = "fee_bill_lines"

    bill_id = Column(
        UUID(as_uuid=True),
        ForeignKey("fee_bills.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    invoice_line_id = Column(
        UUID(as_uuid=True),
        ForeignKey("invoice_lines.id", ondelete="CASCADE"),
        nullable=False,
    )
    fee_item_id = Column(
        UUID(as_uuid=True),
        ForeignKey("fee_items.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    #: The line's place on the bill, from 0 (accounting keeps no order).
    sequence = Column(Integer, nullable=False, default=0, server_default="0")

    fee_item = relationship("FeeItem")

    __table_args__ = (
        UniqueConstraint("invoice_line_id", name="uq_fee_bill_lines_invoice_line"),
    )


# ── Receipts ──────────────────────────────────────────────────────────────────


class FeeReceipt(Chattered, BaseModel):
    """One payment a person made for a student, spread over the student's
    bills: an accounting payment per bill (``allocations``)."""

    __tablename__ = "fee_receipts"
    __chatter_model__ = "fee_receipts"
    __chatter_track__ = {"status": "Status"}

    number = Column(String(32), nullable=False)
    student_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_students.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    date = Column(Date, nullable=False)
    journal_id = Column(
        UUID(as_uuid=True),
        ForeignKey("journals.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    amount = Column(Numeric(12, 2), nullable=False)
    reference = Column(String(100), nullable=True)
    payer_name = Column(String(120), nullable=True)
    status = Column(
        Enum(ReceiptStatus, name="fee_receipt_status", native_enum=True),
        nullable=False,
        default=ReceiptStatus.posted,
        server_default=ReceiptStatus.posted.value,
    )
    void_reason = Column(String(500), nullable=True)
    voided_at = Column(DateTime(timezone=True), nullable=True)
    voided_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: When the receipt was emailed to the guardians; set once.
    emailed_at = Column(DateTime(timezone=True), nullable=True)
    #: Paid online: the gateway payment it came from (Phase 10).
    online_transaction_id = Column(
        UUID(as_uuid=True),
        ForeignKey("opay_transactions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    student = relationship("SchStudent", lazy="joined")
    journal = relationship("Journal", lazy="joined")
    created_by = relationship("User", foreign_keys=[created_by_id])
    voided_by = relationship("User", foreign_keys=[voided_by_id])
    allocations = relationship(
        "FeeReceiptAllocation",
        back_populates="receipt",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("company_id", "number", name="uq_fee_receipts_number"),
        CheckConstraint(
            "amount > 0 AND amount <= 9999999999.99", name="ck_fee_receipts_amount"
        ),
        Index("ix_fee_receipts_company_date", "company_id", "date"),
    )

    @property
    def title(self) -> str:
        who = self.student.full_name if self.student is not None else ""
        return f"{self.number} · {who}".strip(" ·")


register_chatter_model(
    FeeReceipt, app_name="fees", title_field="title", label="Fee receipt"
)


class FeeReceiptAllocation(BaseModel):
    """The part of a receipt paid on one bill: one accounting payment."""

    __tablename__ = "fee_receipt_allocations"

    receipt_id = Column(
        UUID(as_uuid=True),
        ForeignKey("fee_receipts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    bill_id = Column(
        UUID(as_uuid=True),
        ForeignKey("fee_bills.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    payment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("payments.id", ondelete="RESTRICT"),
        nullable=False,
    )
    amount = Column(Numeric(12, 2), nullable=False)

    receipt = relationship("FeeReceipt", back_populates="allocations")
    bill = relationship("FeeBill", lazy="joined")
    payment = relationship("Payment", lazy="joined")

    __table_args__ = (
        UniqueConstraint("payment_id", name="uq_fee_receipt_allocations_payment"),
        CheckConstraint(
            "amount > 0 AND amount <= 9999999999.99",
            name="ck_fee_receipt_allocations_amount",
        ),
    )


# ── Reminders ─────────────────────────────────────────────────────────────────


fee_reminder_bills = Table(
    "fee_reminder_bills",
    Base.metadata,
    Column(
        "reminder_id",
        UUID(as_uuid=True),
        ForeignKey("fee_reminders.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "bill_id",
        UUID(as_uuid=True),
        ForeignKey("fee_bills.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class FeeReminder(BaseModel):
    """A fee reminder emailed to a student's guardians: the overdue bills it
    named and their total. A bill is named in at most the settings' maximum
    number of reminders."""

    __tablename__ = "fee_reminders"

    student_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sch_students.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    amount = Column(Numeric(12, 2), nullable=False)
    sent_to = Column(String(1000), nullable=False)
    sent_at = Column(DateTime(timezone=True), nullable=False)
    kind = Column(
        Enum(ReminderKind, name="fee_reminder_kind", native_enum=True), nullable=False
    )
    sent_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    student = relationship("SchStudent", lazy="joined")
    sent_by = relationship("User")
    bills = relationship("FeeBill", secondary=fee_reminder_bills)


# Records other modules' rows point at can't be deleted: say why.
for _name, _message in {
    "fee_items_income_account_id_fkey": (
        "This account is used by fee items and can't be deleted."
    ),
    "fee_structure_lines_fee_item_id_fkey": (
        "This fee item is used by fee structures and can't be deleted. "
        "Make it inactive instead."
    ),
    "fee_student_options_fee_item_id_fkey": (
        "Students are opted into this fee item, so it can't be deleted. "
        "Make it inactive instead."
    ),
    "fee_discounts_fee_item_id_fkey": (
        "Discounts are given on this fee item, so it can't be deleted. "
        "Make it inactive instead."
    ),
    "fee_bill_lines_fee_item_id_fkey": (
        "This fee item is on bills, so it can't be deleted. Make it inactive instead."
    ),
    "fee_structures_academic_year_id_fkey": (
        "Fee structures are set for this academic year, so it can't be deleted."
    ),
    "fee_structures_grade_level_id_fkey": (
        "Fee structures are set for this grade level, so it can't be deleted."
    ),
    "fee_structures_programme_id_fkey": (
        "Fee structures are set for this programme, so it can't be deleted."
    ),
    "fee_structure_lines_term_id_fkey": (
        "Fee structure lines are set for this term, so it can't be removed."
    ),
    "fee_student_options_academic_year_id_fkey": (
        "Students have optional fee items in this academic year, so it can't be "
        "deleted."
    ),
    "fee_discounts_academic_year_id_fkey": (
        "Fee discounts are given for this academic year, so it can't be deleted."
    ),
    "fee_bills_student_id_fkey": "This student has fee bills and can't be deleted.",
    "fee_bills_term_id_fkey": (
        "Fee bills were raised for this term, so it can't be removed."
    ),
    "fee_bills_class_id_fkey": "This class has fee bills and can't be deleted.",
    "fee_bills_invoice_id_fkey": (
        "This invoice is a school fee bill: delete or cancel it in Fees."
    ),
    "fee_receipts_student_id_fkey": (
        "This student has fee receipts and can't be deleted."
    ),
    "fee_receipts_journal_id_fkey": (
        "Fee receipts were recorded in this journal, so it can't be deleted."
    ),
    "fee_receipt_allocations_bill_id_fkey": (
        "Payments were recorded on this bill, so it can't be deleted."
    ),
    "fee_receipt_allocations_payment_id_fkey": (
        "This payment belongs to a fee receipt: void the receipt in Fees."
    ),
    "fee_reminders_student_id_fkey": (
        "Fee reminders were sent for this student, so they can't be deleted."
    ),
    "uq_fee_items_name": "A fee item with that name already exists.",
    "uq_fee_structures_level": (
        "This grade level already has a fee structure for the year."
    ),
    "uq_fee_structures_programme": (
        "This grade level and programme already have a fee structure for the year."
    ),
    "uq_fee_bills_live_term": "This student already has a bill for the term.",
    "uq_fee_student_options": "The student is already opted into that item.",
    "uq_fee_receipts_number": "That receipt number is already used.",
}.items():
    register_constraint_message(_name, _message)
