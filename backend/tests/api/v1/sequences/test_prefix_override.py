"""`prefix` on `next_by_code`/`next_by_id`: a caller can override a
sequence's own stored prefix for one draw, without touching the row.

Lets a caller compose its own per-call prefix (e.g. per-study or per-site)
over one shared counter, rather than needing a separate `Sequence` row for
every prefix variant.
"""

from __future__ import annotations

import uuid

from api.v1.sequences import services
from api.v1.sequences.schemas import SequenceCreate


def _make_sequence(db, company_id, *, code=None, prefix="P-"):
    data = SequenceCreate(
        name=f"Probe {uuid.uuid4().hex[:8]}",
        code=code,
        implementation="no_gap",
        prefix=prefix,
        suffix="",
        number_next=1,
        padding=4,
        company_id=company_id,
    )
    sequence = services.create_sequence(db, data)
    db.commit()
    db.refresh(sequence)
    return sequence


# ── Service layer ───────────────────────────────────────────────────────────


def test_next_by_id_uses_the_sequences_own_prefix_by_default(db, seeded_company):
    sequence = _make_sequence(db, seeded_company.id, prefix="PO-")
    drawn = services.next_by_id(db, sequence.id, company_id=seeded_company.id)
    db.commit()
    assert drawn.formatted == "PO-0001"


def test_next_by_id_prefix_overrides_the_stored_one(db, seeded_company):
    sequence = _make_sequence(db, seeded_company.id, prefix="PO-")
    drawn = services.next_by_id(
        db, sequence.id, company_id=seeded_company.id, prefix="SITE-B-"
    )
    db.commit()
    assert drawn.formatted == "SITE-B-0001"


def test_next_by_code_prefix_overrides_the_stored_one(db, seeded_company):
    code = f"probe_{uuid.uuid4().hex[:8]}"
    _make_sequence(db, seeded_company.id, code=code, prefix="PO-")

    drawn = services.next_by_code(db, seeded_company.id, code, prefix="SITE-B-")
    db.commit()
    assert drawn.formatted == "SITE-B-0001"


def test_prefix_override_does_not_change_the_stored_row(db, seeded_company):
    sequence = _make_sequence(db, seeded_company.id, prefix="PO-")
    services.next_by_id(
        db, sequence.id, company_id=seeded_company.id, prefix="ONE-OFF-"
    )
    db.commit()

    db.refresh(sequence)
    assert sequence.prefix == "PO-"

    # The row's own prefix is still in effect on the very next draw.
    drawn = services.next_by_id(db, sequence.id, company_id=seeded_company.id)
    db.commit()
    assert drawn.formatted == "PO-0002"


def test_prefix_override_still_resolves_template_tokens(db, seeded_company):
    sequence = _make_sequence(db, seeded_company.id, prefix="PO-")
    drawn = services.next_by_id(
        db,
        sequence.id,
        company_id=seeded_company.id,
        prefix="SITE/%(range_year)s/",
    )
    db.commit()
    assert drawn.formatted.startswith("SITE/20")
    assert drawn.formatted.endswith("/0001")


def test_prefix_override_with_an_unknown_token_is_refused(db, seeded_company):
    sequence = _make_sequence(db, seeded_company.id, prefix="PO-")
    try:
        services.next_by_id(
            db,
            sequence.id,
            company_id=seeded_company.id,
            prefix="%(not_a_real_token)s-",
        )
        raised = False
    except ValueError:
        raised = True
    assert raised, "an unknown placeholder in the override must be refused"


# ── HTTP layer ────────────────────────────────────────────────────────────


def test_draw_next_by_code_endpoint_accepts_a_prefix_query_param(
    client, admin_auth_headers, seeded_company
):
    code = f"probe_{uuid.uuid4().hex[:8]}"
    created = client.post(
        "/sequences/",
        headers=admin_auth_headers,
        json={
            "name": "Probe",
            "code": code,
            "implementation": "no_gap",
            "prefix": "PO-",
            "padding": 4,
        },
    )
    assert created.status_code == 201, created.text

    drawn = client.get(
        f"/sequences/next?code={code}&prefix=SITE-B-",
        headers=admin_auth_headers,
    )
    assert drawn.status_code == 200, drawn.text
    assert drawn.json()["formatted"] == "SITE-B-0001"


def test_draw_next_by_code_endpoint_rejects_an_unknown_token_prefix(
    client, admin_auth_headers, seeded_company
):
    code = f"probe_{uuid.uuid4().hex[:8]}"
    created = client.post(
        "/sequences/",
        headers=admin_auth_headers,
        json={
            "name": "Probe",
            "code": code,
            "implementation": "no_gap",
            "prefix": "PO-",
            "padding": 4,
        },
    )
    assert created.status_code == 201, created.text

    drawn = client.get(
        f"/sequences/next?code={code}&prefix=%(not_a_real_token)s-",
        headers=admin_auth_headers,
    )
    assert drawn.status_code == 422, drawn.text
