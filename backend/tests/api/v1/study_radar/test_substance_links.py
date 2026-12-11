"""Booking an existing Substance Tracker register row onto a study.

"Book in a substance" used to open Substance Tracker's own Register form and
create a brand-new row. These cover the replacement: picking an EXISTING
substance from the study's own side, which never creates one, lets the same
substance serve several studies (`st_substance_study_link` is many-to-many),
and — the point of the new `manage_substances` verb — works for a plain Study
Radar role with no Substance Tracker group at all.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from api.v1.substance_tracker.models import SubstanceKind
from api.v1.substance_tracker.schemas import SubstanceCreate, SubstanceUsageCreate
from api.v1.substance_tracker.services.substances import create_substance, record_usage


def _create_study(client, headers, **overrides):
    response = client.post(
        "/study_radar/studies",
        headers=headers,
        json={"title": "Substance-linked study", **overrides},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_substance(
    db,
    *,
    company_id,
    name=None,
    kind=SubstanceKind.reagent,
    amount_received="1000.0000",
):
    from api.v1.sequences.seed import seed_sequences_for_company

    seed_sequences_for_company(db, company_id)
    db.commit()
    substance = create_substance(
        db,
        SubstanceCreate(
            kind=kind,
            name=name or f"Reagent {uuid.uuid4().hex[:6]}",
            amount_received=Decimal(amount_received),
        ),
        company_id=company_id,
        actor_id=None,
    )
    return str(substance.id)


def _any_user_id(db, *, company_id) -> str:
    from api.v1.users.models import User

    user = db.query(User).filter(User.company_id == company_id).first()
    return str(user.id)


def _record_usage(
    db,
    substance_id,
    *,
    company_id,
    actor_id,
    study_id=None,
    starting_weight="50.0000",
    ending_weight=None,
):
    usage = record_usage(
        db,
        substance_id,
        SubstanceUsageCreate(
            study_id=study_id,
            datetime_out=datetime(2026, 5, 1, tzinfo=UTC),
            starting_weight=Decimal(starting_weight),
            ending_weight=Decimal(ending_weight) if ending_weight is not None else None,
            datetime_in=(
                datetime(2026, 5, 1, 1, tzinfo=UTC)
                if ending_weight is not None
                else None
            ),
        ),
        company_id=company_id,
        actor_id=actor_id,
    )
    return str(usage.id)


class TestListAndSearch:
    def test_a_new_study_has_no_substances_linked(
        self, client, db, seeded_company, sr_coordinator_headers
    ):
        study = _create_study(client, sr_coordinator_headers)
        response = client.get(
            f"/study_radar/studies/{study['id']}/substances",
            headers=sr_coordinator_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json() == []

    def test_search_finds_an_unlinked_substance(
        self, client, db, seeded_company, sr_coordinator_headers
    ):
        study = _create_study(client, sr_coordinator_headers)
        substance_id = _create_substance(
            db, company_id=seeded_company.id, name="Sodium chloride"
        )
        response = client.get(
            f"/study_radar/studies/{study['id']}/substances/search?q=Sodium",
            headers=sr_coordinator_headers,
        )
        assert response.status_code == 200, response.text
        ids = [row["id"] for row in response.json()]
        assert substance_id in ids

    def test_search_excludes_substances_already_linked_to_this_study(
        self, client, db, seeded_company, sr_coordinator_headers
    ):
        study = _create_study(client, sr_coordinator_headers)
        substance_id = _create_substance(
            db, company_id=seeded_company.id, name="Already linked reagent"
        )
        link = client.post(
            f"/study_radar/studies/{study['id']}/substances",
            headers=sr_coordinator_headers,
            json={"substance_id": substance_id},
        )
        assert link.status_code == 200, link.text

        response = client.get(
            f"/study_radar/studies/{study['id']}/substances/search?q=Already",
            headers=sr_coordinator_headers,
        )
        assert response.status_code == 200, response.text
        ids = [row["id"] for row in response.json()]
        assert substance_id not in ids


class TestLinkAndUnlink:
    def test_study_coordinator_can_link_with_no_substance_tracker_group(
        self, client, db, seeded_company, sr_coordinator_headers
    ):
        """The point of `manage_substances`: this role holds no Pharmacy
        group at all, and must still be able to book an existing substance
        onto their own study."""
        study = _create_study(client, sr_coordinator_headers)
        substance_id = _create_substance(db, company_id=seeded_company.id)

        response = client.post(
            f"/study_radar/studies/{study['id']}/substances",
            headers=sr_coordinator_headers,
            json={"substance_id": substance_id},
        )
        assert response.status_code == 200, response.text
        assert response.json()["id"] == substance_id

        listed = client.get(
            f"/study_radar/studies/{study['id']}/substances",
            headers=sr_coordinator_headers,
        )
        assert [row["id"] for row in listed.json()] == [substance_id]

    def test_linking_the_same_substance_twice_is_idempotent(
        self, client, db, seeded_company, sr_coordinator_headers
    ):
        study = _create_study(client, sr_coordinator_headers)
        substance_id = _create_substance(db, company_id=seeded_company.id)

        for _ in range(2):
            response = client.post(
                f"/study_radar/studies/{study['id']}/substances",
                headers=sr_coordinator_headers,
                json={"substance_id": substance_id},
            )
            assert response.status_code == 200, response.text

        listed = client.get(
            f"/study_radar/studies/{study['id']}/substances",
            headers=sr_coordinator_headers,
        )
        assert [row["id"] for row in listed.json()] == [substance_id]

    def test_one_substance_can_be_linked_to_several_studies(
        self, client, db, seeded_company, sr_coordinator_headers
    ):
        """One-to-many, the whole point: a test article isn't cloned per study."""
        study_a = _create_study(client, sr_coordinator_headers)
        study_b = _create_study(client, sr_coordinator_headers)
        substance_id = _create_substance(db, company_id=seeded_company.id)

        for study in (study_a, study_b):
            response = client.post(
                f"/study_radar/studies/{study['id']}/substances",
                headers=sr_coordinator_headers,
                json={"substance_id": substance_id},
            )
            assert response.status_code == 200, response.text

        for study in (study_a, study_b):
            listed = client.get(
                f"/study_radar/studies/{study['id']}/substances",
                headers=sr_coordinator_headers,
            )
            assert [row["id"] for row in listed.json()] == [substance_id]

    def test_unlink_removes_it_from_this_study_only(
        self, client, db, seeded_company, sr_coordinator_headers
    ):
        study_a = _create_study(client, sr_coordinator_headers)
        study_b = _create_study(client, sr_coordinator_headers)
        substance_id = _create_substance(db, company_id=seeded_company.id)
        for study in (study_a, study_b):
            client.post(
                f"/study_radar/studies/{study['id']}/substances",
                headers=sr_coordinator_headers,
                json={"substance_id": substance_id},
            )

        unlinked = client.delete(
            f"/study_radar/studies/{study_a['id']}/substances/{substance_id}",
            headers=sr_coordinator_headers,
        )
        assert unlinked.status_code == 204, unlinked.text

        assert (
            client.get(
                f"/study_radar/studies/{study_a['id']}/substances",
                headers=sr_coordinator_headers,
            ).json()
            == []
        )
        assert [
            row["id"]
            for row in client.get(
                f"/study_radar/studies/{study_b['id']}/substances",
                headers=sr_coordinator_headers,
            ).json()
        ] == [substance_id]

    def test_unlinking_a_substance_not_booked_onto_the_study_404s(
        self, client, db, seeded_company, sr_coordinator_headers
    ):
        study = _create_study(client, sr_coordinator_headers)
        substance_id = _create_substance(db, company_id=seeded_company.id)
        response = client.delete(
            f"/study_radar/studies/{study['id']}/substances/{substance_id}",
            headers=sr_coordinator_headers,
        )
        assert response.status_code == 404

    def test_link_unknown_study_404s(
        self, client, db, seeded_company, sr_coordinator_headers
    ):
        substance_id = _create_substance(db, company_id=seeded_company.id)
        response = client.post(
            f"/study_radar/studies/{uuid.uuid4()}/substances",
            headers=sr_coordinator_headers,
            json={"substance_id": substance_id},
        )
        assert response.status_code == 404

    def test_link_unknown_substance_404s(self, client, sr_coordinator_headers):
        study = _create_study(client, sr_coordinator_headers)
        response = client.post(
            f"/study_radar/studies/{study['id']}/substances",
            headers=sr_coordinator_headers,
            json={"substance_id": str(uuid.uuid4())},
        )
        assert response.status_code == 404


class TestPermissions:
    def test_guest_can_list_but_cannot_link_or_unlink(
        self, client, db, seeded_company, sr_coordinator_headers, sr_guest_headers
    ):
        """Guest holds `read` but not `manage_substances`."""
        study = _create_study(client, sr_coordinator_headers)
        substance_id = _create_substance(db, company_id=seeded_company.id)

        listed = client.get(
            f"/study_radar/studies/{study['id']}/substances",
            headers=sr_guest_headers,
        )
        assert listed.status_code == 200, listed.text

        link = client.post(
            f"/study_radar/studies/{study['id']}/substances",
            headers=sr_guest_headers,
            json={"substance_id": substance_id},
        )
        assert link.status_code == 403

    def test_study_director_and_admin_can_also_link(
        self,
        client,
        db,
        seeded_company,
        sr_coordinator_headers,
        sr_director_headers,
        sr_admin_headers,
    ):
        study = _create_study(client, sr_coordinator_headers)
        for headers in (sr_director_headers, sr_admin_headers):
            substance_id = _create_substance(db, company_id=seeded_company.id)
            response = client.post(
                f"/study_radar/studies/{study['id']}/substances",
                headers=headers,
                json={"substance_id": substance_id},
            )
            assert response.status_code == 200, response.text


class TestAmountUsed:
    """How much of a linked substance THIS study has drawn — its own slice of
    the ledger, not the substance's register-wide total."""

    def test_reports_this_studys_own_withdrawals_only(
        self, client, db, seeded_company, sr_coordinator_headers
    ):
        study_a = _create_study(client, sr_coordinator_headers)
        study_b = _create_study(client, sr_coordinator_headers)
        substance_id = _create_substance(db, company_id=seeded_company.id)
        actor_id = _any_user_id(db, company_id=seeded_company.id)

        for study in (study_a, study_b):
            client.post(
                f"/study_radar/studies/{study['id']}/substances",
                headers=sr_coordinator_headers,
                json={"substance_id": substance_id},
            )

        _record_usage(
            db,
            substance_id,
            company_id=seeded_company.id,
            actor_id=actor_id,
            study_id=study_a["id"],
            starting_weight="50.0000",
            ending_weight="30.0000",
        )
        _record_usage(
            db,
            substance_id,
            company_id=seeded_company.id,
            actor_id=actor_id,
            study_id=study_b["id"],
            starting_weight="100.0000",
            ending_weight="90.0000",
        )

        rows_a = client.get(
            f"/study_radar/studies/{study_a['id']}/substances",
            headers=sr_coordinator_headers,
        ).json()
        rows_b = client.get(
            f"/study_radar/studies/{study_b['id']}/substances",
            headers=sr_coordinator_headers,
        ).json()
        assert Decimal(rows_a[0]["amount_used"]) == Decimal("20.0000")
        assert Decimal(rows_b[0]["amount_used"]) == Decimal("10.0000")

    def test_an_open_checkout_does_not_count_until_it_closes(
        self, client, db, seeded_company, sr_coordinator_headers
    ):
        study = _create_study(client, sr_coordinator_headers)
        substance_id = _create_substance(db, company_id=seeded_company.id)
        actor_id = _any_user_id(db, company_id=seeded_company.id)
        client.post(
            f"/study_radar/studies/{study['id']}/substances",
            headers=sr_coordinator_headers,
            json={"substance_id": substance_id},
        )

        _record_usage(
            db,
            substance_id,
            company_id=seeded_company.id,
            actor_id=actor_id,
            study_id=study["id"],
            starting_weight="50.0000",
        )

        rows = client.get(
            f"/study_radar/studies/{study['id']}/substances",
            headers=sr_coordinator_headers,
        ).json()
        assert Decimal(rows[0]["amount_used"]) == Decimal("0")

    def test_a_withdrawal_recorded_with_no_study_counts_for_neither(
        self, client, db, seeded_company, sr_coordinator_headers
    ):
        study = _create_study(client, sr_coordinator_headers)
        substance_id = _create_substance(db, company_id=seeded_company.id)
        actor_id = _any_user_id(db, company_id=seeded_company.id)
        client.post(
            f"/study_radar/studies/{study['id']}/substances",
            headers=sr_coordinator_headers,
            json={"substance_id": substance_id},
        )

        _record_usage(
            db,
            substance_id,
            company_id=seeded_company.id,
            actor_id=actor_id,
            study_id=None,
            starting_weight="50.0000",
            ending_weight="10.0000",
        )

        rows = client.get(
            f"/study_radar/studies/{study['id']}/substances",
            headers=sr_coordinator_headers,
        ).json()
        assert Decimal(rows[0]["amount_used"]) == Decimal("0")
