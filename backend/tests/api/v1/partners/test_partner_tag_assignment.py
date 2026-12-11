# Transferred from the partner_tags module → tags now live under /partners/tags.
def _new_tag(client, headers, name):
    return client.post("/partners/tags", json={"name": name}, headers=headers).json()


def _new_partner(client, headers):
    return client.post(
        "/partners/",
        json={"partner_type": "individual", "name": "P"},
        headers=headers,
    ).json()


def test_set_tags_replaces_full_list(client, partners_editor_headers):
    t1 = _new_tag(client, partners_editor_headers, "T1")
    t2 = _new_tag(client, partners_editor_headers, "T2")
    p = _new_partner(client, partners_editor_headers)
    r = client.post(
        f"/partners/{p['id']}/tags",
        json={"tag_ids": [t1["id"], t2["id"]]},
        headers=partners_editor_headers,
    )
    assert r.status_code == 200
    assert {t["id"] for t in r.json()["tags"]} == {t1["id"], t2["id"]}

    # Replacing with [t1] only must drop t2.
    r2 = client.post(
        f"/partners/{p['id']}/tags",
        json={"tag_ids": [t1["id"]]},
        headers=partners_editor_headers,
    )
    assert {t["id"] for t in r2.json()["tags"]} == {t1["id"]}


def test_set_tags_empty_clears(client, partners_editor_headers):
    t1 = _new_tag(client, partners_editor_headers, "XX")
    p = _new_partner(client, partners_editor_headers)
    client.post(
        f"/partners/{p['id']}/tags",
        json={"tag_ids": [t1["id"]]},
        headers=partners_editor_headers,
    )
    r = client.post(
        f"/partners/{p['id']}/tags",
        json={"tag_ids": []},
        headers=partners_editor_headers,
    )
    assert r.json()["tags"] == []


def test_set_tags_cross_company_rejected(client, partners_editor_headers, db):
    from api.v1.company.models import Company
    from api.v1.partners.models import PartnerTag

    other = Company(company_name="Outside Co for Tags")
    db.add(other)
    db.commit()
    db.refresh(other)
    rogue = PartnerTag(company_id=other.id, name="Rogue")
    db.add(rogue)
    db.commit()
    db.refresh(rogue)
    p = _new_partner(client, partners_editor_headers)
    r = client.post(
        f"/partners/{p['id']}/tags",
        json={"tag_ids": [str(rogue.id)]},
        headers=partners_editor_headers,
    )
    assert r.status_code == 422


def test_set_tags_requires_editor(
    client, partners_viewer_headers, partners_editor_headers
):
    t1 = _new_tag(client, partners_editor_headers, "ZZ")
    p = client.post(
        "/partners/",
        json={"partner_type": "individual", "name": "P"},
        headers=partners_editor_headers,
    ).json()
    r = client.post(
        f"/partners/{p['id']}/tags",
        json={"tag_ids": [t1["id"]]},
        headers=partners_viewer_headers,
    )
    assert r.status_code == 403
