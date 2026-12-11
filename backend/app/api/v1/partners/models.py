import enum

from sqlalchemy import (
    Boolean,
    Column,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from core.model import BaseModel


class PartnerType(str, enum.Enum):
    company = "company"
    individual = "individual"


class Partner(Chattered, BaseModel):
    __tablename__ = "partners"
    # The contact page shows the thread and its scheduled activities (CRM
    # rebuild, decision N6: opt-in per page — quotations, contacts,
    # opportunities). No field tracking: a contact's edits are not a history
    # anyone asked for.
    __chatter_model__ = "partners"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    partner_type = Column(
        Enum(PartnerType, name="partner_type", native_enum=True),
        nullable=False,
        default=PartnerType.individual,
    )
    name = Column(String(255), nullable=False, index=True)
    ref = Column(String(64), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    is_customer = Column(Boolean, nullable=False, default=False)
    is_vendor = Column(Boolean, nullable=False, default=False)

    parent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )
    job_position = Column(String(128), nullable=True)

    email = Column(String(254), nullable=True)
    phone = Column(String(32), nullable=True)
    mobile = Column(String(32), nullable=True)
    website = Column(String(2048), nullable=True)

    address_line1 = Column(String(255), nullable=True)
    address_line2 = Column(String(255), nullable=True)
    city = Column(String(100), nullable=True)
    state = Column(String(100), nullable=True)
    postal_code = Column(String(20), nullable=True)
    country = Column(String(100), nullable=True)

    currency = Column(String(3), nullable=False, default="USD")
    tax_id = Column(String(64), nullable=True)
    payment_terms = Column(Integer, nullable=True)

    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    notes = Column(Text, nullable=True)
    # Customer pricelist assignment (§4.14) — commercial field; the FK landed
    # with Phase 2 (PROD-304b). Children inherit via propagation (§8.12).
    pricelist_id = Column(
        UUID(as_uuid=True),
        ForeignKey("pricelists.id", ondelete="SET NULL"),
        nullable=True,
    )

    parent = relationship(
        "Partner", remote_side="Partner.id", back_populates="children"
    )
    children = relationship("Partner", back_populates="parent", passive_deletes=True)
    user = relationship("User", back_populates="partner", passive_deletes=True)
    employee = relationship(
        "Employee", back_populates="partner", uselist=False, passive_deletes=True
    )
    tags = relationship(
        "PartnerTag",
        secondary="partner_tag_links",
        back_populates="partners",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("company_id", "ref", name="uq_partner_ref_per_company"),
        UniqueConstraint("company_id", "user_id", name="uq_partner_user_per_company"),
        Index("ix_partners_company_active", "company_id", "is_active"),
        Index("ix_partners_company_customer", "company_id", "is_customer"),
        Index("ix_partners_company_vendor", "company_id", "is_vendor"),
    )


class PartnerTag(BaseModel):
    __tablename__ = "partner_tags"

    name = Column(String(64), nullable=False)
    color = Column(String(20), nullable=True)

    partners = relationship(
        "Partner",
        secondary="partner_tag_links",
        back_populates="tags",
        passive_deletes=True,
    )

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_partner_tag_name_per_company"),
    )


class PartnerTagLink(BaseModel):
    __tablename__ = "partner_tag_links"

    partner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="CASCADE"),
        nullable=False,
    )
    tag_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partner_tags.id", ondelete="CASCADE"),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("partner_id", "tag_id", name="uq_partner_tag_link"),
    )


# Registered beside the model, as sales and crm do: the registry is an
# in-memory allow-list read at request time.
register_chatter_model(
    Partner, app_name="partners", title_field="name", label="Contact"
)
