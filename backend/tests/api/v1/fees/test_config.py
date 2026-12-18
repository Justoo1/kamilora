"""Configuration: settings, fee items, structures (uniqueness, line checks,
copying to another year)."""

from .conftest import F, fget, fpost


def test_settings_validate_journals(client, db, school, fee_manager, books):
    h = fee_manager["headers"]
    j = books["journals"]
    from api.v1.company.models import EmailNotificationSetting
    from core.email_settings import FEES_BILLS

    db.add(
        EmailNotificationSetting(
            company_id=school.id, category=FEES_BILLS, enabled=False
        )
    )
    db.commit()
    out = fget(client, h, "/settings")
    assert out["sales_journal"] is None and out["due_days"] == 14
    assert out["emails"] == {"bills": False, "receipts": True, "reminders": True}, (
        "each kind follows its own switch (the test stack's default is on)"
    )
    r = client.put(
        f"{F}/settings", headers=h, json={"sales_journal_id": j["cash"]["id"]}
    )
    assert r.status_code == 422 and "not a sales journal" in r.text
    r = client.put(
        f"{F}/settings", headers=h, json={"payment_journal_ids": [j["sales"]["id"]]}
    )
    assert r.status_code == 422 and "not a cash or bank journal" in r.text
    r = client.put(f"{F}/settings", headers=h, json={"reminder_repeat_days": 0})
    assert r.status_code == 422
    r = client.put(
        f"{F}/settings",
        headers=h,
        json={
            "sales_journal_id": j["sales"]["id"],
            "payment_journal_ids": [j["bank"]["id"], j["cash"]["id"]],
            "reminders_enabled": True,
            "reminder_max_count": 2,
        },
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert [x["name"] for x in out["payment_journals"]] == ["Bank", "Cash"]
    assert out["reminders_enabled"] and out["reminder_max_count"] == 2
    options = fget(client, h, "/options/journals", kind="payment")
    assert {o["name"] for o in options} == {"Cash", "Bank", "Mobile money"}
    assert [a["code"] for a in fget(client, h, "/options/income-accounts")] == [
        "4000",
        "4100",
        "4200",
    ]


def test_fee_items(client, fee_manager, books, configured):
    h = fee_manager["headers"]
    a = books["accounts"]
    r = client.post(
        f"{F}/items",
        headers=h,
        json={"name": " tuition ", "income_account_id": a["other"]["id"]},
    )
    assert r.status_code == 422 and "already exists" in r.text
    r = client.post(
        f"{F}/items",
        headers=h,
        json={"name": "Books", "income_account_id": a["expense"]["id"]},
    )
    assert r.status_code == 422 and "not an income account" in r.text
    books_item = fpost(
        client, h, "/items", {"name": "Books", "income_account_id": a["other"]["id"]}
    )
    r = client.patch(
        f"{F}/items/{books_item['id']}", headers=h, json={"is_active": False}
    )
    assert r.json()["is_active"] is False
    names = [i["name"] for i in fget(client, h, "/items")]
    assert "Books" not in names
    assert "Books" in [
        i["name"] for i in fget(client, h, "/items", include_inactive="true")
    ]
    r = client.delete(f"{F}/items/{books_item['id']}", headers=h)
    assert r.status_code == 204


def test_items_in_use_are_kept(client, fee_manager, structure, configured):
    h = fee_manager["headers"]
    tuition = configured["items"]["Tuition"]
    r = client.delete(f"{F}/items/{tuition['id']}", headers=h)
    assert r.status_code == 409
    out = fpost(
        client,
        h,
        "/items/bulk-delete",
        {"ids": [tuition["id"], configured["items"]["Feeding"]["id"]]},
        200,
    )
    assert out["deleted"] == 0 and len(out["failed"]) == 2


def test_structures(client, fee_manager, setup, structure, configured):
    h = fee_manager["headers"]
    items = configured["items"]
    assert structure["title"] == "Primary 3 — 2025/26"
    assert structure["base_per_term"] == 1500
    body = {
        "academic_year_id": setup["this_year"]["id"],
        "grade_level_id": setup["p3"]["id"],
        "lines": [{"fee_item_id": items["Tuition"]["id"], "amount": "900"}],
    }
    r = client.post(f"{F}/structures", headers=h, json=body)
    assert r.status_code == 422 and "already has a fee structure" in r.text

    # An item once per term; a term of another year is refused.
    p4 = {**body, "grade_level_id": setup["p4"]["id"]}
    r = client.post(
        f"{F}/structures",
        headers=h,
        json={
            **p4,
            "lines": [
                {"fee_item_id": items["Tuition"]["id"], "amount": "900"},
                {
                    "fee_item_id": items["Tuition"]["id"],
                    "amount": "100",
                    "term_id": setup["this_year"]["terms"][0]["id"],
                },
            ],
        },
    )
    assert r.status_code == 422 and "already on the structure" in r.text

    # Copying to the next year (which has no terms in the fixture): its
    # term-only lines need a term with the same number there.
    r = client.post(
        f"{F}/structures/{structure['id']}/copy",
        headers=h,
        json={"academic_year_id": setup["next_year"]["id"]},
    )
    assert r.status_code == 422 and "has no term 1" in r.text

    plain = fpost(client, h, "/structures", p4)
    copy = fpost(
        client,
        h,
        f"/structures/{plain['id']}/copy",
        {"academic_year_id": setup["next_year"]["id"]},
    )
    assert copy["academic_year"]["name"] == "2026/27"
    assert [(ln["fee_item"]["name"], ln["amount"]) for ln in copy["lines"]] == [
        ("Tuition", 900)
    ]

    page = fget(client, h, "/structures", academic_year_id=setup["this_year"]["id"])
    assert page["total"] == 2
    assert fget(client, h, "/structures", q="Primary 4")["total"] == 2

    out = fpost(
        client, h, "/structures/bulk-delete", {"ids": [plain["id"], copy["id"]]}, 200
    )
    assert out["deleted"] == 2


def test_copy_a_whole_year(client, fee_manager, bursar, setup, structure, configured):
    """School's year-end screen copies every structure of a year at once."""
    h = fee_manager["headers"]
    items = configured["items"]
    plain = fpost(
        client,
        h,
        "/structures",
        {
            "academic_year_id": setup["this_year"]["id"],
            "grade_level_id": setup["p4"]["id"],
            "lines": [{"fee_item_id": items["Tuition"]["id"], "amount": "900"}],
        },
    )
    years = {
        "from_year_id": setup["this_year"]["id"],
        "to_year_id": setup["next_year"]["id"],
    }
    preview = fget(client, h, "/structures/copy-year", **years)
    assert preview["to_year"] == "2026/27"
    by_name = {s["name"]: s for s in preview["structures"]}
    # Primary 3 has a Term 1-only line and next year has no terms yet.
    assert by_name["Primary 3"]["status"] == "skip"
    assert "has no term 1" in by_name["Primary 3"]["reason"]
    assert by_name["Primary 4"]["status"] == "copy"
    assert by_name["Primary 4"]["total"] == 900

    out = fpost(client, h, "/structures/copy-year", years, 200)
    assert [c["name"] for c in out["copied"]] == ["Primary 4"]
    assert [s["name"] for s in out["skipped"]] == ["Primary 3"]
    again = fpost(client, h, "/structures/copy-year", years, 200)
    assert again["copied"] == []
    assert {s["name"]: s["reason"] for s in again["skipped"]}["Primary 4"] == (
        "2026/27 already has a fee structure for it."
    )
    assert plain["id"] not in {c["structure_id"] for c in out["copied"]}

    r = client.get(f"{F}/structures/copy-year", headers=bursar["headers"], params=years)
    assert r.status_code == 403
    r = client.post(
        f"{F}/structures/copy-year",
        headers=h,
        json={**years, "to_year_id": years["from_year_id"]},
    )
    assert r.status_code == 422
