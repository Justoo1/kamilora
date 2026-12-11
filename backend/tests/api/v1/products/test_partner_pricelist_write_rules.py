"""PROD-304b/c: partner pricelist write rules (§4.14, res_partner.py:35,
44-45) — country change clears only a COUNTRY-DERIVED stored pricelist;
manual picks survive; pricelist_id is a commercial field propagating from
the parent company to child contacts (children carry no independent value);
FK writes validate an active in-tenant pricelist.
"""

import uuid

from api.v1.products.models import pricelist_countries

from ._pricing_helpers import make_pricelist


def _mk_partner(client, headers, **fields):
    resp = client.post(
        "/partners/",
        json={
            "name": f"P {uuid.uuid4().hex[:6]}",
            "partner_type": fields.pop("partner_type", "company"),
            **fields,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _put(client, headers, partner_id, expect=200, **fields):
    resp = client.put(f"/partners/{partner_id}", json=fields, headers=headers)
    assert resp.status_code == expect, resp.text
    return resp.json()


def _add_countries(db, company_id, pricelist, codes):
    db.execute(
        pricelist_countries.insert(),
        [
            {
                "pricelist_id": pricelist.id,
                "country_code": c,
                "company_id": company_id,
            }
            for c in codes
        ],
    )
    db.commit()


def test_country_change_clears_country_derived_pricelist(
    client, db, seeded_company, partner_admin_headers
):
    gh_pl = make_pricelist(db, seeded_company.id, name="Ghana PL")
    _add_countries(db, seeded_company.id, gh_pl, ["GH"])
    partner = _mk_partner(client, partner_admin_headers, country="GH")
    _put(client, partner_admin_headers, partner["id"], pricelist_id=str(gh_pl.id))

    moved = _put(client, partner_admin_headers, partner["id"], country="US")
    # The stored pricelist was country-derived (it targets GH, not US) —
    # cleared so §5.5 re-resolves.
    assert moved["pricelist_id"] is None


def test_country_change_keeps_manually_chosen_pricelist(
    client, db, seeded_company, partner_admin_headers
):
    # A pricelist with NO country targeting is a manual pick — survives.
    manual = make_pricelist(db, seeded_company.id, name="Manual PL")
    partner = _mk_partner(client, partner_admin_headers, country="GH")
    _put(client, partner_admin_headers, partner["id"], pricelist_id=str(manual.id))

    moved = _put(client, partner_admin_headers, partner["id"], country="US")
    assert moved["pricelist_id"] == str(manual.id)


def test_commercial_field_propagates_to_children(
    client, db, seeded_company, partner_admin_headers
):
    pl = make_pricelist(db, seeded_company.id, name="Corp PL")
    parent = _mk_partner(client, partner_admin_headers, partner_type="company")
    child = _mk_partner(
        client,
        partner_admin_headers,
        partner_type="individual",
        parent_id=parent["id"],
    )

    _put(client, partner_admin_headers, parent["id"], pricelist_id=str(pl.id))

    child_view = client.get(
        f"/partners/{child['id']}", headers=partner_admin_headers
    ).json()
    assert child_view["pricelist_id"] == str(pl.id)
    # The child shows the PARENT's resolved value (§8.12).
    assert child_view["resolved_pricelist_id"] == str(pl.id)
    assert child_view["resolved_pricelist_name"] == "Corp PL"


def test_child_has_no_independent_pricelist(
    client, db, seeded_company, partner_admin_headers
):
    pl = make_pricelist(db, seeded_company.id, name="Indep PL")
    parent = _mk_partner(client, partner_admin_headers, partner_type="company")
    child = _mk_partner(
        client,
        partner_admin_headers,
        partner_type="individual",
        parent_id=parent["id"],
    )

    _put(
        client,
        partner_admin_headers,
        child["id"],
        expect=422,
        pricelist_id=str(pl.id),
    )


def test_invalid_pricelist_fk_422(client, db, seeded_company, partner_admin_headers):
    partner = _mk_partner(client, partner_admin_headers)
    # Unknown id.
    _put(
        client,
        partner_admin_headers,
        partner["id"],
        expect=422,
        pricelist_id=str(uuid.uuid4()),
    )
    # Archived pricelist is not assignable either.
    archived = make_pricelist(db, seeded_company.id, name="Old", active=False)
    _put(
        client,
        partner_admin_headers,
        partner["id"],
        expect=422,
        pricelist_id=str(archived.id),
    )
