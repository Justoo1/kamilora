"""The two study documents, rendered from fixture templates and read back
with python-docx: the right figures, the right change orders, the right
substances, and the right people allowed to ask for them."""

from datetime import date

from .conftest import BASE, DOCX_MIME, make_docx, make_study, paragraphs, upload

CO_TEMPLATE = make_docx(
    [
        "Change Order for {{study_number}} – {{study_title}}",
        "Sponsor: {{partner_id_name}}, {{address}}, {{city}}, {{country}}",
        "MSA: {{date_of_msa}} Order: {{order_number}} Count: {{number_of_change_orders}}",
        "1.1 {{change_order_line_text11}} {{change_order_price11}}",
        "1.2 {{change_order_line_text12}} {{change_order_price12}}",
        "2.1 {{change_order_line_text21}} {{change_order_price21}}",
        "Base {{study_value}} CO {{str_change_order_value}} Total {{total_value}}",
        "{% for co in change_orders %}{{co.name}}: {{co.total}}; {% endfor %}",
    ]
)

FORMULATION_TEMPLATE = make_docx(
    [
        "TA1 {{test_substance1}} / {{test_substance_batch1}} / {{test_substance_exp_date1}}",
        "TA2 {{test_substance2}} / {{test_substance_batch2}} / {{test_substance_exp_date2}}",
        "TA3 {{test_substance3}}",
        "Vehicle {{Vehicle}} ({{solution_id}}) exp {{reagent_expiration_date}}",
        "{% for t in test_substances %}{{t.number}}:{{t.name}};{% endfor %}",
    ]
)


def _upload_co(client, manager):
    response = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="change_order",
        data=CO_TEMPLATE,
    )
    assert response.status_code == 201, response.text


def _upload_formulation(client, manager):
    response = upload(
        client,
        manager["headers"],
        entity="study",
        discriminator="formulation_sheet",
        data=FORMULATION_TEMPLATE,
    )
    assert response.status_code == 201, response.text


def test_manager_exports_the_change_order(client, manager, study):
    _upload_co(client, manager)
    response = client.get(
        f"{BASE}/exports/studies/{study.id}/change-order",
        headers=manager["headers"],
        params={"msa_date": "2025-03-01"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith(DOCX_MIME)
    assert (
        'filename="S00042 Change Order.docx"' in response.headers["content-disposition"]
    )

    text = paragraphs(response.content)
    assert text[0] == "Change Order for S00042 – Rat toxicology, 28 day"
    assert text[1] == (
        "Sponsor: Deciphera Pharmaceuticals, 200 Smith Street, Suite 9, Waltham, United States"
    )
    # Drafts print with the approved ones (Nii, SPEC q10); in creation order.
    assert text[2] == "MSA: 01-Mar-2025 Order: SO0007 Count: 3"
    assert text[3] == "1.1 Extra histology $ 1,500"
    assert text[4] == "1.2 Second necropsy $ 250.50"
    assert text[5] == "2.1 Not yet agreed $ 9,999"
    # The change-order value and total are summed from the orders printed,
    # so the page adds up (Study Radar's stored value counts approved only).
    assert text[6] == "Base 10,000 CO 12,549.50 Total 22,549.50"
    assert text[7] == "CO-1: $ 1,750.50; CO-2: $ 9,999; CO-3: $ 800; "


def test_a_blank_msa_prints_the_underscore_line(client, manager, study):
    _upload_co(client, manager)
    response = client.get(
        f"{BASE}/exports/studies/{study.id}/change-order", headers=manager["headers"]
    )
    assert response.status_code == 200, response.text
    assert paragraphs(response.content)[2].startswith(
        "MSA: _______________________ Order:"
    )


def test_who_may_export_what(client, manager, verifier, reader, study):
    """Odoo drew "Export CO To Word" for the Manager and "Formulation Sheet"
    for the Formulation Sheet Verifier; the User had neither button."""
    _upload_co(client, manager)
    _upload_formulation(client, manager)
    co = f"{BASE}/exports/studies/{study.id}/change-order"
    sheet = f"{BASE}/exports/studies/{study.id}/formulation-sheet"
    assert client.get(co, headers=manager["headers"]).status_code == 200
    assert client.get(sheet, headers=manager["headers"]).status_code == 403
    assert client.get(co, headers=verifier["headers"]).status_code == 403
    assert client.get(sheet, headers=verifier["headers"]).status_code == 200
    assert client.get(co, headers=reader["headers"]).status_code == 403
    assert client.get(sheet, headers=reader["headers"]).status_code == 403


def test_a_verifier_exports_the_formulation_sheet(
    client, manager, verifier, study, substances
):
    _upload_formulation(client, manager)
    response = client.get(
        f"{BASE}/exports/studies/{study.id}/formulation-sheet",
        headers=verifier["headers"],
    )
    assert response.status_code == 200, response.text
    assert (
        'filename="S00042 Formulation Sheet.docx"'
        in response.headers["content-disposition"]
    )
    text = paragraphs(response.content)
    assert text[0] == "TA1 Diclofenac sodium / BCCB7633 / 24-Feb-2027"
    assert text[1] == "TA2 DP-9004 / LOT-9 / "
    assert text[2] == "TA3 "  # no third test article: blank, not an error
    assert text[3] == "Vehicle 0.5% methylcellulose (RG-2001) exp 31-Dec-2026"
    assert text[4] == "1:Diclofenac sodium;2:DP-9004;"
    # The veterinary medicine on the same study is not a test article.
    assert not any("Ketamine" in p for p in text)


def test_a_study_with_only_a_reagent_still_gets_its_vehicle(
    client, db, dm_company, manager, verifier, sponsor
):
    """Odoo skipped the reagents whenever a study had no test substances."""
    from .conftest import make_study, make_substance

    study = make_study(
        db, dm_company, number="S00099", sponsor=sponsor, change_orders=[]
    )
    make_substance(db, dm_company, study, kind="reagent", number="RG-7", name="Saline")
    _upload_formulation(client, manager)
    response = client.get(
        f"{BASE}/exports/studies/{study.id}/formulation-sheet",
        headers=verifier["headers"],
    )
    assert response.status_code == 200, response.text
    assert paragraphs(response.content)[3] == "Vehicle Saline (RG-7) exp "


def test_a_missing_template_is_a_404_that_names_the_document(client, verifier, study):
    response = client.get(
        f"{BASE}/exports/studies/{study.id}/formulation-sheet",
        headers=verifier["headers"],
    )
    assert response.status_code == 404, response.text
    detail = response.json()
    assert detail["code"] == "template.missing"
    assert "Formulation Sheet" in detail["message"]


def test_the_summary_says_what_each_button_would_produce(
    client, manager, reader, study, substances
):
    _upload_co(client, manager)
    response = client.get(
        f"{BASE}/exports/studies/{study.id}", headers=reader["headers"]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["study_number"] == "S00042"
    assert body["sponsor_name"] == "Deciphera Pharmaceuticals"
    assert body["order_number"] == "SO0007"
    assert body["approved_change_orders"] == 2
    assert body["draft_change_orders"] == 1
    assert body["test_articles"] == 2
    assert body["reagents"] == 1
    assert {t["discriminator"]: t["uploaded"] for t in body["templates"]} == {
        "change_order": True,
        "formulation_sheet": False,
    }
    # Ready (uploaded, every variable matched), but set up on no study: no
    # study page shows its button (Nii, 2026-10-17).
    assert {t["discriminator"]: t["ready"] for t in body["templates"]} == {
        "change_order": True,
        "formulation_sheet": False,
    }
    assert not any(t["on_record"] for t in body["templates"])


def test_each_study_has_its_own_template_and_the_rest_use_the_default(
    client, db, dm_company, manager, study
):
    """Nii, 2026-10-17: "one template per document per record, plus an
    optional default for every other record". Two studies get their own
    Change Order template and their page's button; a third uses the default
    and exports from the Exports page."""
    from api.v1.document_management.models import DocumentTemplate

    second = make_study(
        db, dm_company, number="S00043", title="Second", order_number="SO0008"
    )
    third = make_study(
        db, dm_company, number="S00044", title="Third", order_number="SO0009"
    )

    def co(lines, record=None, name=None, tag_map=None):
        return upload(
            client,
            manager["headers"],
            entity="study",
            discriminator="change_order",
            data=make_docx(lines),
            name=name,
            record=record,
            tag_map=tag_map,
        )

    own = co(
        ["Own: {{study_number}} {{Client_Name}}"],
        record=study.id,
        name="CO first study",
        tag_map={"Client_Name": "partner_id_name"},
    )
    assert own.status_code == 201, own.text
    assert co(["Second: {{study_number}}"], record=second.id).status_code == 201
    assert co(["Default: {{study_number}}"], name="CO default").status_code == 201

    # One per study, and one default.
    again = co(["Again: {{study_number}}"], record=study.id)
    assert again.status_code == 409, again.text
    assert again.json()["code"] == "template.kind_taken"
    assert "for S00042" in again.json()["message"]
    assert "CO first study" in again.json()["message"]
    another_default = co(["Again: {{study_number}}"])
    assert another_default.status_code == 409
    assert "default Change Order template" in another_default.json()["message"]
    assert "CO default" in another_default.json()["message"]

    # Each study prints from its own template, the third from the default.
    def printed(study_id):
        response = client.get(
            f"{BASE}/exports/studies/{study_id}/change-order",
            headers=manager["headers"],
        )
        if response.status_code != 200:
            return response.json()["code"]
        return paragraphs(response.content)[0]

    assert printed(study.id) == "Own: S00042 Deciphera Pharmaceuticals"
    assert printed(second.id) == "Second: S00043"
    assert printed(third.id) == "Default: S00044"

    # The page's button follows the study's own template.
    def flags(study_id):
        body = client.get(
            f"{BASE}/exports/studies/{study_id}", headers=manager["headers"]
        ).json()
        t = next(t for t in body["templates"] if t["discriminator"] == "change_order")
        return t["uploaded"], t["ready"], t["on_record"]

    assert flags(study.id) == (True, True, True)
    assert flags(second.id) == (True, True, True)
    assert flags(third.id) == (True, True, False)

    # The list names each template's study; the default first.
    listed = client.get(f"{BASE}/templates", headers=manager["headers"]).json()
    assert [
        (t["name"], (t["sample_record"] or {}).get("label")) for t in listed["items"]
    ] == [
        ("CO default", None),
        ("CO first study", "S00042"),
        ("Change Order", "S00043"),
    ]

    # Without a default, a study with no template of its own has none.
    default_id = next(t["id"] for t in listed["items"] if t["name"] == "CO default")
    assert (
        client.delete(
            f"{BASE}/templates/{default_id}", headers=manager["headers"]
        ).status_code
        == 204
    )
    assert printed(third.id) == "template.missing"
    assert flags(third.id) == (False, False, False)
    assert printed(study.id) == "Own: S00042 Deciphera Pharmaceuticals"

    # A template saved before mapping, a variable still open, shows no button.
    template = db.get(DocumentTemplate, own.json()["id"])
    template.tag_map = {}
    db.commit()
    assert flags(study.id) == (True, False, False)


def test_another_tenants_study_is_not_found(
    client, manager, other_tenant_manager, study
):
    _upload_co(client, manager)
    other = other_tenant_manager["headers"]
    assert (
        client.get(f"{BASE}/exports/studies/{study.id}", headers=other).status_code
        == 404
    )
    assert (
        client.get(
            f"{BASE}/exports/studies/{study.id}/change-order", headers=other
        ).status_code
        == 404
    )


def test_dates_on_the_sheet_follow_the_odoo_format():
    from api.v1.document_management.contexts.study import format_date, format_number

    assert format_date(date(2027, 2, 24)) == "24-Feb-2027"
    assert format_date(None) == ""
    assert format_number(1500) == "1,500"
    assert format_number("250.5") == "250.50"
    assert format_number(None) == ""
