import time
import uuid


def _create_type(client, headers, prefix: str = "DT") -> dict:
    suffix = uuid.uuid4().hex[:6]
    payload = {
        "name": f"Doc Type {suffix}",
        "code_prefix": f"{prefix}-{suffix}",
    }
    response = client.post(
        "/sop_tracker/document_types/", json=payload, headers=headers
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_doc(
    client, headers, name: str, type_id: str, owner_id: str | None = None
) -> dict:
    body = {"name": name, "type_id": type_id}
    if owner_id is not None:
        body["owner_id"] = owner_id
    response = client.post("/sop_tracker/documents/", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _me_id(client, headers) -> str:
    response = client.get("/users/me", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["id"]


def test_filter_by_type_id(client, sop_admin_headers):
    type_a = _create_type(client, sop_admin_headers)
    type_b = _create_type(client, sop_admin_headers)

    tag = uuid.uuid4().hex[:6].capitalize()
    for i in range(2):
        _create_doc(client, sop_admin_headers, f"Alpha {tag} A{i}", type_a["id"])
    for i in range(2):
        _create_doc(client, sop_admin_headers, f"Beta {tag} B{i}", type_b["id"])

    resp = client.get(
        f"/sop_tracker/documents/?type_id={type_a['id']}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["total"] == 2

    resp = client.get(
        f"/sop_tracker/documents/?type_id={type_b['id']}", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["total"] == 2


def test_filter_by_owner_id(client, sop_admin_headers, sop_super_user_headers):
    admin_id = _me_id(client, sop_admin_headers)
    super_id = _me_id(client, sop_super_user_headers)

    type_row = _create_type(client, sop_admin_headers)

    _create_doc(
        client, sop_admin_headers, "Admin Doc One", type_row["id"], owner_id=admin_id
    )
    _create_doc(
        client, sop_admin_headers, "Admin Doc Two", type_row["id"], owner_id=admin_id
    )
    _create_doc(
        client, sop_admin_headers, "Super Doc One", type_row["id"], owner_id=super_id
    )

    resp = client.get(
        f"/sop_tracker/documents/?owner_id={admin_id}&type_id={type_row['id']}",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 2
    assert all(item["owner_id"] == admin_id for item in items)


def test_filter_active_false_returns_inactive_only(client, db, sop_admin_headers):
    from api.v1.sop_tracker.models import Document

    type_row = _create_type(client, sop_admin_headers)
    active_doc = _create_doc(client, sop_admin_headers, "Active One", type_row["id"])
    _create_doc(client, sop_admin_headers, "Active Two", type_row["id"])
    inactive_doc = _create_doc(
        client, sop_admin_headers, "To Be Inactive", type_row["id"]
    )

    doc = (
        db.query(Document).filter(Document.id == uuid.UUID(inactive_doc["id"])).first()
    )
    assert doc is not None
    doc.active = False
    db.commit()

    resp = client.get(
        f"/sop_tracker/documents/?active=false&type_id={type_row['id']}",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == inactive_doc["id"]

    resp = client.get(
        f"/sop_tracker/documents/?active=true&type_id={type_row['id']}",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    ids = {item["id"] for item in resp.json()["items"]}
    assert active_doc["id"] in ids
    assert inactive_doc["id"] not in ids


def test_search_q_matches_name(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    tag = uuid.uuid4().hex[:6]
    _create_doc(client, sop_admin_headers, f"Alpha Protocol {tag}", type_row["id"])
    _create_doc(client, sop_admin_headers, f"Beta Procedure {tag}", type_row["id"])

    resp = client.get(
        f"/sop_tracker/documents/?q=alpha+protocol+{tag}",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["name"].startswith("Alpha Protocol")


def test_search_q_matches_code_prefix(client, sop_admin_headers):
    suffix = uuid.uuid4().hex[:6]
    qc_payload = {
        "name": f"QC Type {suffix}",
        "code_prefix": f"QCLAB-{suffix}",
    }
    sop_payload = {
        "name": f"SOP Type {suffix}",
        "code_prefix": f"SOP-{suffix}",
    }
    qc_resp = client.post(
        "/sop_tracker/document_types/", json=qc_payload, headers=sop_admin_headers
    )
    assert qc_resp.status_code == 201, qc_resp.text
    qc_type = qc_resp.json()
    sop_resp = client.post(
        "/sop_tracker/document_types/", json=sop_payload, headers=sop_admin_headers
    )
    assert sop_resp.status_code == 201, sop_resp.text
    sop_type = sop_resp.json()

    _create_doc(client, sop_admin_headers, f"QcDocOne {suffix}", qc_type["id"])
    _create_doc(client, sop_admin_headers, f"QcDocTwo {suffix}", qc_type["id"])
    _create_doc(client, sop_admin_headers, f"SopDocOne {suffix}", sop_type["id"])

    resp = client.get(
        f"/sop_tracker/documents/?q=qclab-{suffix}",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 2
    assert all(item["type_id"] == qc_type["id"] for item in items)


def test_search_q_matches_numeric_code(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    tag = uuid.uuid4().hex[:6]
    doc = _create_doc(
        client, sop_admin_headers, f"Numeric Code Doc {tag}", type_row["id"]
    )
    assert doc["type_count"] == 1

    resp = client.get(
        "/sop_tracker/documents/?q=001",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    ids = {item["id"] for item in resp.json()["items"]}
    assert doc["id"] in ids


def test_search_q_matches_full_code(client, sop_admin_headers):
    """TS1-17: a search for the code as displayed ("KG:041", "KG:041:00")
    finds the document — not only its prefix or number on their own."""
    type_row = _create_type(client, sop_admin_headers)
    other_type = _create_type(client, sop_admin_headers)
    doc = _create_doc(
        client,
        sop_admin_headers,
        f"Full Code Doc {uuid.uuid4().hex[:6]}",
        type_row["id"],
    )
    _create_doc(
        client,
        sop_admin_headers,
        f"Other Code Doc {uuid.uuid4().hex[:6]}",
        other_type["id"],
    )
    prefix = type_row["code_prefix"]

    for term in (f"{prefix}:001", f"{prefix}:001:00", f"{prefix.lower()}:001"):
        resp = client.get(
            "/sop_tracker/documents/", params={"q": term}, headers=sop_admin_headers
        )
        assert resp.status_code == 200, resp.text
        assert [item["id"] for item in resp.json()["items"]] == [doc["id"]], term

    resp = client.get(
        "/sop_tracker/documents/",
        params={"q": f"{prefix}:002"},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == []


def test_search_q_treats_percent_literally(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    tag = uuid.uuid4().hex[:6]
    with_percent = _create_doc(
        client, sop_admin_headers, f"Yield 100% {tag}", type_row["id"]
    )
    _create_doc(client, sop_admin_headers, f"Yield 1000 {tag}", type_row["id"])

    resp = client.get(
        "/sop_tracker/documents/",
        params={"q": f"100% {tag}"},
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert [item["id"] for item in resp.json()["items"]] == [with_percent["id"]]


def test_sort_name_desc(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    tag = uuid.uuid4().hex[:6].capitalize()
    _create_doc(client, sop_admin_headers, f"Charlie {tag}", type_row["id"])
    _create_doc(client, sop_admin_headers, f"Alpha {tag}", type_row["id"])
    _create_doc(client, sop_admin_headers, f"Bravo {tag}", type_row["id"])

    resp = client.get(
        f"/sop_tracker/documents/?type_id={type_row['id']}&sort=name_desc",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    names = [item["name"] for item in resp.json()["items"]]
    assert names == [f"Charlie {tag}", f"Bravo {tag}", f"Alpha {tag}"]


def test_sort_created_at_asc(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    tag = uuid.uuid4().hex[:6].capitalize()
    first = _create_doc(client, sop_admin_headers, f"First {tag}", type_row["id"])
    time.sleep(0.05)
    second = _create_doc(client, sop_admin_headers, f"Second {tag}", type_row["id"])
    time.sleep(0.05)
    third = _create_doc(client, sop_admin_headers, f"Third {tag}", type_row["id"])

    resp = client.get(
        f"/sop_tracker/documents/?type_id={type_row['id']}&sort=created_at_asc",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    ids = [item["id"] for item in resp.json()["items"]]
    assert ids == [first["id"], second["id"], third["id"]]


def test_sort_code_asc(client, sop_admin_headers):
    suffix = uuid.uuid4().hex[:6]
    aaa_payload = {"name": f"AAA Type {suffix}", "code_prefix": f"AAA-{suffix}"}
    zzz_payload = {"name": f"ZZZ Type {suffix}", "code_prefix": f"ZZZ-{suffix}"}
    aaa = client.post(
        "/sop_tracker/document_types/", json=aaa_payload, headers=sop_admin_headers
    ).json()
    zzz = client.post(
        "/sop_tracker/document_types/", json=zzz_payload, headers=sop_admin_headers
    ).json()

    tag = suffix.capitalize()
    zzz_doc = _create_doc(client, sop_admin_headers, f"ZzDoc {tag}", zzz["id"])
    aaa_doc = _create_doc(client, sop_admin_headers, f"AaDoc {tag}", aaa["id"])

    resp = client.get(
        f"/sop_tracker/documents/?q={tag.lower()}&sort=code_asc",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    ids = [item["id"] for item in resp.json()["items"]]
    assert ids == [aaa_doc["id"], zzz_doc["id"]]


def test_combined_filter(client, sop_admin_headers):
    type_x = _create_type(client, sop_admin_headers)
    type_y = _create_type(client, sop_admin_headers)
    tag = uuid.uuid4().hex[:6].capitalize()

    _create_doc(client, sop_admin_headers, f"Alpha One {tag}", type_x["id"])
    _create_doc(client, sop_admin_headers, f"Alpha Two {tag}", type_x["id"])
    _create_doc(client, sop_admin_headers, f"Beta One {tag}", type_x["id"])
    _create_doc(client, sop_admin_headers, f"Alpha Three {tag}", type_y["id"])

    resp = client.get(
        f"/sop_tracker/documents/?type_id={type_x['id']}&active=true&q=alpha&sort=name_desc",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    names = [item["name"] for item in items]
    assert len(items) == 2
    assert names == [f"Alpha Two {tag}", f"Alpha One {tag}"]


def test_pagination_works_with_filters(client, sop_admin_headers):
    type_row = _create_type(client, sop_admin_headers)
    tag = uuid.uuid4().hex[:6].capitalize()
    for i in range(5):
        _create_doc(client, sop_admin_headers, f"Page Doc {tag} {i}", type_row["id"])

    resp = client.get(
        f"/sop_tracker/documents/?type_id={type_row['id']}&size=2&page=1",
        headers=sop_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["items"]) == 2
    assert body["total"] == 5
    assert body["pages"] == 3


def _insert_approved_version(db, company_id, document_id, owner_id, date_effective):
    """Insert an approved SopVersion with a set effective date (drives review_status)."""
    import uuid as _uuid
    from datetime import UTC, datetime

    from api.v1.sop_tracker.models import SopVersion, SopVersionState

    v = SopVersion(
        id=_uuid.uuid4(),
        company_id=company_id,
        document_id=document_id,
        state=SopVersionState.approved,
        owner_id=owner_id,
        rev_number=1,
        revision_count=1,
        datetime_approved=datetime.now(UTC),
        date_effective=date_effective,
    )
    db.add(v)
    db.commit()
    db.refresh(v)
    return v


def test_review_status_defaults_to_no_review_date(client, sop_admin_headers):
    """Docs with no approved version have no effective date → no_review_date,
    and the field is surfaced on the list item."""
    type_row = _create_type(client, sop_admin_headers)
    tag = uuid.uuid4().hex[:6].capitalize()
    for i in range(3):
        _create_doc(client, sop_admin_headers, f"Rev {tag} {i}", type_row["id"])

    base = client.get(
        f"/sop_tracker/documents/?type_id={type_row['id']}",
        headers=sop_admin_headers,
    )
    assert base.status_code == 200, base.text
    items = base.json()["items"]
    assert len(items) == 3
    assert all(it["review_status"] == "no_review_date" for it in items)
    assert all(it["most_current_version_id"] is None for it in items)

    no_date = client.get(
        f"/sop_tracker/documents/?type_id={type_row['id']}&review_status=no_review_date",
        headers=sop_admin_headers,
    )
    assert no_date.json()["total"] == 3
    current = client.get(
        f"/sop_tracker/documents/?type_id={type_row['id']}&review_status=current",
        headers=sop_admin_headers,
    )
    assert current.json()["total"] == 0


def test_review_status_filters_by_computed_status(
    client, db, seeded_company, sop_admin_headers
):
    """An approved version with a backdated effective date is overdue; one with
    a recent effective date is current. The filter and the list field reflect it."""
    from datetime import UTC, datetime, timedelta

    owner_id = uuid.UUID(_me_id(client, sop_admin_headers))
    type_row = _create_type(client, sop_admin_headers)
    tag = uuid.uuid4().hex[:6].capitalize()

    overdue_doc = _create_doc(client, sop_admin_headers, f"Ovd {tag}", type_row["id"])
    current_doc = _create_doc(client, sop_admin_headers, f"Cur {tag}", type_row["id"])

    # next_review = effective + 2y. Effective 3y ago → overdue; today → current.
    _insert_approved_version(
        db,
        seeded_company.id,
        uuid.UUID(overdue_doc["id"]),
        owner_id,
        datetime.now(UTC) - timedelta(days=365 * 3),
    )
    cur_version = _insert_approved_version(
        db,
        seeded_company.id,
        uuid.UUID(current_doc["id"]),
        owner_id,
        datetime.now(UTC),
    )

    overdue = client.get(
        f"/sop_tracker/documents/?type_id={type_row['id']}&review_status=overdue",
        headers=sop_admin_headers,
    )
    assert overdue.status_code == 200, overdue.text
    ovd_items = overdue.json()["items"]
    assert [it["id"] for it in ovd_items] == [overdue_doc["id"]]
    assert ovd_items[0]["review_status"] == "overdue"

    current = client.get(
        f"/sop_tracker/documents/?type_id={type_row['id']}&review_status=current",
        headers=sop_admin_headers,
    )
    cur_items = current.json()["items"]
    assert [it["id"] for it in cur_items] == [current_doc["id"]]
    assert cur_items[0]["review_status"] == "current"
    assert cur_items[0]["most_current_version_id"] == str(cur_version.id)
