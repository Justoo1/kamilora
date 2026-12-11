"""DB-level invariants for ERP-101 schema.

These tests bypass the HTTP layer and assert that the constraints declared in
models.py + the migration actually hold at the Postgres level.
"""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError


def _new_partner(db, company_id, **overrides):
    from api.v1.partners.models import Partner, PartnerType

    defaults = {
        "id": uuid.uuid4(),
        "company_id": company_id,
        "partner_type": PartnerType.individual,
        "name": "Test Person",
    }
    defaults.update(overrides)
    return Partner(**defaults)


class TestSchemaConstraints:
    def test_company_id_not_null_on_partners(self, db, seeded_company):
        from api.v1.partners.models import Partner, PartnerType

        partner = Partner(
            id=uuid.uuid4(),
            partner_type=PartnerType.individual,
            name="No Company",
        )
        db.add(partner)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_unique_ref_per_company(self, db, seeded_company):
        a = _new_partner(db, seeded_company.id, name="A", ref="SHARED")
        b = _new_partner(db, seeded_company.id, name="B", ref="SHARED")
        db.add_all([a, b])
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_unique_user_id_per_company_treats_null_as_distinct(
        self, db, seeded_company
    ):
        # Two partners with user_id=NULL in the same company must NOT conflict.
        a = _new_partner(db, seeded_company.id, name="A")
        b = _new_partner(db, seeded_company.id, name="B")
        db.add_all([a, b])
        db.commit()
        # Cleanup so we don't pollute later tests with these throw-aways
        db.delete(a)
        db.delete(b)
        db.commit()


class TestForeignKeyBehaviour:
    def test_parent_delete_sets_child_parent_id_to_null(self, db, seeded_company):
        from api.v1.partners.models import PartnerType

        parent = _new_partner(
            db, seeded_company.id, partner_type=PartnerType.company, name="Parent"
        )
        db.add(parent)
        db.flush()
        child = _new_partner(
            db,
            seeded_company.id,
            partner_type=PartnerType.individual,
            name="Child",
            parent_id=parent.id,
        )
        db.add(child)
        db.commit()

        db.delete(parent)
        db.commit()
        db.refresh(child)
        assert child.parent_id is None

        db.delete(child)
        db.commit()

    def test_partner_delete_cascades_to_tag_links(self, db, seeded_company):
        from api.v1.partners.models import (
            PartnerTag,
            PartnerTagLink,
            PartnerType,
        )

        partner = _new_partner(
            db, seeded_company.id, partner_type=PartnerType.individual, name="P"
        )
        tag = PartnerTag(id=uuid.uuid4(), company_id=seeded_company.id, name="vip")
        db.add_all([partner, tag])
        db.flush()
        link = PartnerTagLink(
            id=uuid.uuid4(),
            company_id=seeded_company.id,
            partner_id=partner.id,
            tag_id=tag.id,
        )
        db.add(link)
        db.commit()

        db.delete(partner)
        db.commit()

        remaining = (
            db.query(PartnerTagLink).filter(PartnerTagLink.tag_id == tag.id).all()
        )
        assert remaining == []

        db.delete(tag)
        db.commit()

    def test_tag_delete_cascades_to_tag_links(self, db, seeded_company):
        from api.v1.partners.models import (
            PartnerTag,
            PartnerTagLink,
            PartnerType,
        )

        partner = _new_partner(
            db, seeded_company.id, partner_type=PartnerType.individual, name="P2"
        )
        tag = PartnerTag(id=uuid.uuid4(), company_id=seeded_company.id, name="prio")
        db.add_all([partner, tag])
        db.flush()
        link = PartnerTagLink(
            id=uuid.uuid4(),
            company_id=seeded_company.id,
            partner_id=partner.id,
            tag_id=tag.id,
        )
        db.add(link)
        db.commit()

        db.delete(tag)
        db.commit()

        remaining = (
            db.query(PartnerTagLink)
            .filter(PartnerTagLink.partner_id == partner.id)
            .all()
        )
        assert remaining == []

        db.delete(partner)
        db.commit()


class TestPartnerTagConstraints:
    def test_unique_tag_name_per_company(self, db, seeded_company):
        from api.v1.partners.models import PartnerTag

        a = PartnerTag(id=uuid.uuid4(), company_id=seeded_company.id, name="dup")
        b = PartnerTag(id=uuid.uuid4(), company_id=seeded_company.id, name="dup")
        db.add_all([a, b])
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


class TestUserPartnerBackref:
    def test_user_partner_one_to_one_navigation(
        self, client, db, seeded_company, unique_email, user_password
    ):
        from api.v1.partners.models import Partner, PartnerType
        from api.v1.users.models import User
        from core.security import generate_otp

        client.post(
            "/auth/register",
            json={"email": unique_email, "password": user_password},
        )
        user = db.query(User).filter(User.email == unique_email).first()
        otp = generate_otp(user.secret)
        client.post("/auth/verify-email", json={"email": unique_email, "otp": otp})
        db.refresh(user)
        user.company_id = seeded_company.id
        db.commit()

        partner = Partner(
            id=uuid.uuid4(),
            company_id=seeded_company.id,
            partner_type=PartnerType.individual,
            name="Linked",
            user_id=user.id,
        )
        db.add(partner)
        db.commit()
        db.refresh(user)
        assert user.partner is not None
        assert user.partner.id == partner.id

        db.delete(partner)
        db.commit()
