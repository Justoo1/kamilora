"""The Employees app's PDF user guide (/app_guides/hr_employees).

Stored under `hr_employees`, the app's main sub-app: Employee Admin holds its
`configure` verb and so may upload, replace or remove it; any other HR role
can only read it.
"""

from io import BytesIO

import pytest

from ..app_guides.test_app_guides import _PDF_BYTES, _login, _make_grouped_user


def _headers(client, db, company, group):
    creds = _make_grouped_user(client, db, company, groups=[("hr_employees", group)])
    return _login(client, creds)


def _upload(client, headers):
    return client.patch(
        "/app_guides/hr_employees",
        headers=headers,
        files={"file": ("employees.pdf", BytesIO(_PDF_BYTES), "application/pdf")},
    )


def test_employee_admin_can_upload_and_anyone_can_read(client, db, seeded_company):
    admin = _headers(client, db, seeded_company, "Employee Admin")
    resp = _upload(client, admin)
    assert resp.status_code == 200, resp.text
    assert resp.json()["file_name"] == "employees.pdf"

    reader = _headers(client, db, seeded_company, "Employee User")
    pdf = client.get("/app_guides/hr_employees/pdf?inline=true", headers=reader)
    assert pdf.status_code == 200, pdf.text
    assert pdf.content.startswith(b"%PDF")


@pytest.mark.parametrize("group", ["Employee Manager", "Employee User"])
def test_other_hr_roles_cannot_manage_it(client, db, seeded_company, group):
    resp = _upload(client, _headers(client, db, seeded_company, group))
    assert resp.status_code == 403, resp.text
