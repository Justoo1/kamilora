"""An individual put under a company starts with the company's details
(address, phone, website, tax ID, currency, payment terms) and keeps them as
its own to edit. A later change on the company reaches only the contacts that
still carry the company's old value."""

from tests.api.v1.products._pricing_helpers import make_pricelist

ACME = {
    "partner_type": "company",
    "name": "Acme Labs",
    "address_line1": "1 Science Park",
    "address_line2": "Building 4",
    "city": "Boston",
    "state": "MA",
    "postal_code": "02110",
    "country": "US",
    "phone": "+1 617 555 0100",
    "website": "https://acme.example.com",
    "tax_id": "12-3456789",
    "currency": "EUR",
    "payment_terms": 45,
    "email": "hello@acme.example.com",
    "mobile": "+1 617 555 0199",
    "notes": "Key account",
}
INHERITED = {
    k: ACME[k]
    for k in (
        "address_line1",
        "address_line2",
        "city",
        "state",
        "postal_code",
        "country",
        "phone",
        "website",
        "tax_id",
        "currency",
        "payment_terms",
    )
}


def _post(client, headers, **body):
    r = client.post("/partners/", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def _put(client, headers, partner_id, **body):
    r = client.put(f"/partners/{partner_id}", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _get(client, headers, partner_id):
    return client.get(f"/partners/{partner_id}", headers=headers).json()


def test_a_contact_starts_with_its_company_details(client, partners_admin_headers):
    acme = _post(client, partners_admin_headers, **ACME)
    jane = _post(
        client,
        partners_admin_headers,
        partner_type="individual",
        name="Jane Doe",
        parent_id=acme["id"],
    )
    assert {k: jane[k] for k in INHERITED} == INHERITED
    # Personal details are not the company's.
    assert jane["email"] is None
    assert jane["mobile"] is None
    assert jane["notes"] is None


def test_what_the_request_sends_is_kept_blanks_included(client, partners_admin_headers):
    acme = _post(client, partners_admin_headers, **ACME)
    jane = _post(
        client,
        partners_admin_headers,
        partner_type="individual",
        name="Jane Doe",
        parent_id=acme["id"],
        phone="+44 20 7946 0000",
        website=None,
    )
    assert jane["phone"] == "+44 20 7946 0000"
    assert jane["website"] is None
    assert jane["city"] == "Boston"

    # The copy is the contact's own: editing it leaves the company alone.
    edited = _put(client, partners_admin_headers, jane["id"], city="Cambridge")
    assert edited["city"] == "Cambridge"
    assert _get(client, partners_admin_headers, acme["id"])["city"] == "Boston"


def test_a_contact_moved_under_a_company_keeps_what_it_had(
    client, partners_admin_headers
):
    acme = _post(client, partners_admin_headers, **ACME)
    initech = _post(
        client,
        partners_admin_headers,
        partner_type="company",
        name="Initech",
        city="Austin",
        phone="+1 512 555 0100",
        currency="USD",
    )
    bob = _post(
        client,
        partners_admin_headers,
        partner_type="individual",
        name="Bob",
        phone="+1 555 0000",
    )

    # Put under Acme: blanks fill in, his own phone stays.
    bob = _put(client, partners_admin_headers, bob["id"], parent_id=acme["id"])
    assert bob["city"] == "Boston"
    assert bob["tax_id"] == "12-3456789"
    assert bob["phone"] == "+1 555 0000"

    # Moved to Initech: what was still Acme's becomes Initech's.
    bob = _put(client, partners_admin_headers, bob["id"], parent_id=initech["id"])
    assert bob["city"] == "Austin"
    assert bob["currency"] == "USD"
    assert bob["address_line1"] is None
    assert bob["tax_id"] is None
    assert bob["phone"] == "+1 555 0000"


def test_company_changes_reach_contacts_still_carrying_the_old_value(
    client, partners_admin_headers
):
    acme = _post(client, partners_admin_headers, **ACME)
    jane = _post(
        client,
        partners_admin_headers,
        partner_type="individual",
        name="Jane",
        parent_id=acme["id"],
    )
    max_ = _post(
        client,
        partners_admin_headers,
        partner_type="individual",
        name="Max",
        parent_id=acme["id"],
    )
    _put(client, partners_admin_headers, max_["id"], city="Remote", phone=None)

    _put(
        client,
        partners_admin_headers,
        acme["id"],
        city="Cambridge",
        phone="+1 617 555 0200",
        name="Acme Laboratories",
    )

    jane = _get(client, partners_admin_headers, jane["id"])
    assert jane["city"] == "Cambridge"
    assert jane["phone"] == "+1 617 555 0200"
    assert jane["name"] == "Jane"
    max_ = _get(client, partners_admin_headers, max_["id"])
    assert max_["city"] == "Remote"
    assert max_["phone"] is None


def test_editing_a_big_company_keeps_every_contact(client, partners_admin_headers):
    """The detail view lists 20 contacts; saving the company must not drop
    the rest from it."""
    acme = _post(client, partners_admin_headers, **ACME)
    for n in range(23):
        _post(
            client,
            partners_admin_headers,
            partner_type="individual",
            name=f"K{n:02d}",
            parent_id=acme["id"],
        )
    _put(client, partners_admin_headers, acme["id"], city="Cambridge")
    assert _get(client, partners_admin_headers, acme["id"])["children_count"] == 23


def test_a_contact_follows_its_company_pricelist_from_the_start(
    client, db, seeded_company, partners_admin_headers
):
    pl = make_pricelist(db, seeded_company.id, name="Corp PL")
    acme = _post(client, partners_admin_headers, **ACME, pricelist_id=str(pl.id))
    assert acme["pricelist_id"] == str(pl.id)

    jane = _post(
        client,
        partners_admin_headers,
        partner_type="individual",
        name="Jane",
        parent_id=acme["id"],
    )
    assert jane["pricelist_id"] == str(pl.id)

    refused = client.post(
        "/partners/",
        json={
            "partner_type": "individual",
            "name": "Own PL",
            "parent_id": acme["id"],
            "pricelist_id": str(pl.id),
        },
        headers=partners_admin_headers,
    )
    assert refused.status_code == 422
