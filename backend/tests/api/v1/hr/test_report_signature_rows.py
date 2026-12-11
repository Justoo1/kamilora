"""The SIGNATURES block on the printed HR training documents.

Hands-On Training and Training Sessions print just "Prepared by" and one
"Approved by". Hands-on also signs on a Train track in the app, but that row is
hidden on the PDF for now at management's request.
"""

from types import SimpleNamespace

from api.v1.hr import reports


def _signable():
    return SimpleNamespace(
        employee_signed_by=None,
        employee_signature=None,
        employee_signed_date=None,
        approver=SimpleNamespace(id="perform-approver", email="perform@test.com"),
        approver_signature=None,
        approver_signed_date=None,
        approver_train=SimpleNamespace(id="train-approver", email="train@test.com"),
        approver_train_signature=None,
        approver_train_signed_date=None,
    )


def _labels(document_type):
    name_of = reports._make_name_of({})
    rows = reports._signatures_ctx(_signable(), "Jane Smith", name_of, document_type)
    return [(row["label"], row["name"]) for row in rows]


def test_handson_prints_prepared_by_and_one_approved_by():
    assert _labels("handson") == [
        ("Prepared by:", "Jane Smith"),
        ("Approved by:", "perform@test.com"),
    ]


def test_sessions_print_prepared_by_and_approved_by():
    assert _labels("session") == [
        ("Prepared by:", "Jane Smith"),
        ("Approved by:", "perform@test.com"),
    ]


def test_rows_carry_each_signature_id():
    signable = _signable()
    signable.employee_signature_uuid = "employee-sig-id"
    signable.approver_signature_uuid = "approver-sig-id"
    rows = reports._signatures_ctx(
        signable, "Jane Smith", reports._make_name_of({}), "handson"
    )
    assert [row["id"] for row in rows] == ["employee-sig-id", "approver-sig-id"]


def test_unsigned_preview_stub_has_no_ids():
    rows = reports._signatures_ctx(
        _signable(), "Jane Smith", reports._make_name_of({}), "handson"
    )
    assert [row["id"] for row in rows] == [None, None]
