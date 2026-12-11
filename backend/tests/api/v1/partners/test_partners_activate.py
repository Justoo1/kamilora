"""Reactivation of a deactivated partner (NAP-199).

Before this endpoint existed, deactivation was a one-way door: ``DELETE`` set
``is_active = False`` and nothing could set it back — ``PartnerUpdate`` has no
such field — so the record was unreachable through the UI forever.

The gate is ``partners: delete``, deliberately the same right as deactivate,
which is what ``test_editor_cannot_activate`` pins down: a Contact Manager must
not be able to restore what they were never allowed to archive.
"""

import uuid

import pytest

from api.v1.company.models import Company
from api.v1.partners.models import Partner


@pytest.fixture
def deactivated_partner(client, partners_admin_headers):
    created = client.post(
        "/partners/",
        json={"partner_type": "company", "name": "Archived Corp"},
        headers=partners_admin_headers,
    )
    assert created.status_code == 201
    partner_id = created.json()["id"]

    removed = client.delete(f"/partners/{partner_id}", headers=partners_admin_headers)
    assert removed.status_code == 200
    assert removed.json()["is_active"] is False
    return partner_id


@pytest.fixture
def foreign_company(db):
    company = Company(id=uuid.uuid4(), company_name="Activate Other Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    yield company
    db.query(Partner).filter(Partner.company_id == company.id).delete()
    db.commit()


class TestActivate:
    def test_admin_can_reactivate(
        self, client, partners_admin_headers, deactivated_partner
    ):
        response = client.post(
            f"/partners/{deactivated_partner}/activate",
            headers=partners_admin_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["is_active"] is True

    def test_reactivated_partner_returns_to_the_default_list(
        self, client, partners_admin_headers, deactivated_partner
    ):
        """The user-visible point of the fix: not the flag, but the record
        coming back to a list that filters on it."""
        before = client.get("/partners/?size=100", headers=partners_admin_headers)
        assert deactivated_partner not in [p["id"] for p in before.json()["items"]]

        client.post(
            f"/partners/{deactivated_partner}/activate",
            headers=partners_admin_headers,
        )

        after = client.get("/partners/?size=100", headers=partners_admin_headers)
        assert deactivated_partner in [p["id"] for p in after.json()["items"]]

    def test_activating_an_active_partner_conflicts(
        self, client, partners_admin_headers, deactivated_partner
    ):
        first = client.post(
            f"/partners/{deactivated_partner}/activate",
            headers=partners_admin_headers,
        )
        assert first.status_code == 200

        second = client.post(
            f"/partners/{deactivated_partner}/activate",
            headers=partners_admin_headers,
        )
        assert second.status_code == 409
        # The app's exception handler renders HTTPException.detail as
        # {"code", "message"}, not FastAPI's default {"detail"}.
        assert "already active" in second.json()["message"].lower()

    def test_deactivate_activate_round_trips(
        self, client, partners_admin_headers, deactivated_partner
    ):
        client.post(
            f"/partners/{deactivated_partner}/activate",
            headers=partners_admin_headers,
        )
        again = client.delete(
            f"/partners/{deactivated_partner}", headers=partners_admin_headers
        )
        assert again.status_code == 200
        assert again.json()["is_active"] is False

        restored = client.post(
            f"/partners/{deactivated_partner}/activate",
            headers=partners_admin_headers,
        )
        assert restored.status_code == 200
        assert restored.json()["is_active"] is True


class TestActivatePermissions:
    def test_editor_cannot_activate(
        self, client, partners_editor_headers, deactivated_partner
    ):
        """Contact Manager holds create/read/update but not delete. Gating this
        on ``update`` would have let them undo an archive they cannot perform."""
        response = client.post(
            f"/partners/{deactivated_partner}/activate",
            headers=partners_editor_headers,
        )
        assert response.status_code == 403

    def test_viewer_cannot_activate(
        self, client, partners_viewer_headers, deactivated_partner
    ):
        response = client.post(
            f"/partners/{deactivated_partner}/activate",
            headers=partners_viewer_headers,
        )
        assert response.status_code == 403

    def test_unauthenticated_cannot_activate(self, client, deactivated_partner):
        response = client.post(f"/partners/{deactivated_partner}/activate")
        assert response.status_code in (401, 403)

    def test_a_403_leaves_the_partner_deactivated(
        self, client, db, partners_editor_headers, deactivated_partner
    ):
        client.post(
            f"/partners/{deactivated_partner}/activate",
            headers=partners_editor_headers,
        )
        partner = (
            db.query(Partner).filter(Partner.id == uuid.UUID(deactivated_partner)).one()
        )
        db.refresh(partner)
        assert partner.is_active is False


class TestActivateTenantIsolation:
    def test_cross_tenant_activate_returns_404(
        self, client, db, partners_admin_headers, foreign_company
    ):
        foreign = Partner(
            id=uuid.uuid4(),
            company_id=foreign_company.id,
            name="Tenant-B Archived",
            partner_type="company",
            is_active=False,
        )
        db.add(foreign)
        db.commit()

        response = client.post(
            f"/partners/{foreign.id}/activate", headers=partners_admin_headers
        )
        assert response.status_code == 404

        db.refresh(foreign)
        assert foreign.is_active is False

    def test_unknown_id_returns_404(self, client, partners_admin_headers):
        response = client.post(
            f"/partners/{uuid.uuid4()}/activate", headers=partners_admin_headers
        )
        assert response.status_code == 404
