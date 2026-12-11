"""An employee keeps their own CV, training and curriculum up to date with no
training group: only Job & Position is HR's (Nii, 2026-11-12).

  - they edit their own rows and their own CV, never a colleague's;
  - an edit to a reviewed row sends it back for approval, whoever makes it;
  - they delete a row nobody has approved, and edit (not delete) an approved one;
  - Edit Profile on their own record saves the personal details and nothing else.
"""

from .test_curriculum_crud import _curriculum_skill
from .test_cv_crud import _sample_cv
from .test_handson_crud import _employee, _user
from .test_sessions_crud import _training
from .test_training_rbac import _curriculum, _handson, _register_with_groups, _session

APPROVERS = [
    ("hr_training", "Training Approver - Perform"),
    ("hr_training", "Training Approver - Train"),
    ("hr_curriculum", "Curriculum Approver - Perform"),
    ("hr_curriculum", "Curriculum Approver - Train"),
]


def _plain(client, db, company):
    """An employee with no HR or training group, signed in."""
    return _register_with_groups(client, db, company, [], link_employee=True)


def _approver(client, db, company):
    headers, _user_row, _emp = _register_with_groups(client, db, company, APPROVERS)
    return headers


def test_an_employee_edits_their_own_cv_and_not_a_colleagues(
    client, db, seeded_company
):
    me, _u, mine = _plain(client, db, seeded_company)
    saved = client.put(f"/hr/employees/{mine.id}/cv", json=_sample_cv(), headers=me)
    assert saved.status_code == 200, saved.text
    assert saved.json()["experience"][0]["company_name"] == "Acme Labs"

    colleague = _employee(db, seeded_company.id)
    other = client.put(
        f"/hr/employees/{colleague.id}/cv", json=_sample_cv(), headers=me
    )
    assert other.status_code == 403, other.text


def test_an_edit_to_an_approved_handson_row_sends_it_back_for_approval(
    client, db, hr_admin_headers, seeded_company
):
    me, _u, mine = _plain(client, db, seeded_company)
    approver = _approver(client, db, seeded_company)
    record, _e = _handson(client, db, hr_admin_headers, seeded_company.id, mine)
    url = f"/hr/handson/{record['id']}"
    for track in ("perform", "train"):
        assert (
            client.post(f"{url}/{track}/approve", headers=approver).status_code == 200
        )

    # Approved: its owner can't delete it...
    refused = client.delete(url, headers=me)
    assert refused.status_code == 409, refused.text
    assert "Edit it instead" in refused.json()["message"]

    # ...and a save that changes nothing leaves the approval alone.
    same = client.put(url, json={"skill_id": record["skill"]["id"]}, headers=me)
    assert same.status_code == 200, same.text
    assert same.json()["state_perform"] == "approved"

    # A real change sends both tracks back for review.
    edited = client.put(url, json={"description": "Repeated on rats"}, headers=me)
    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert (body["state_perform"], body["state_train"]) == ("submitted", "submitted")
    assert body["date_signed_perform"] is None
    assert body["sent"] is False

    # Not approved any more: now it can go.
    assert client.delete(url, headers=me).status_code == 204


def test_changing_or_removing_a_practice_entry_resets_the_approval(
    client, db, hr_admin_headers, seeded_company
):
    me, _u, mine = _plain(client, db, seeded_company)
    approver = _approver(client, db, seeded_company)
    record, _e = _handson(client, db, hr_admin_headers, seeded_company.id, mine)
    url = f"/hr/handson/{record['id']}"
    added = client.post(
        f"{url}/practices", json={"practiced_on": "2026-01-15"}, headers=me
    )
    practice_id = added.json()["practices"][0]["id"]
    assert client.post(f"{url}/perform/approve", headers=approver).status_code == 200

    edited = client.put(
        f"{url}/practices/{practice_id}", json={"comment": "Supervised"}, headers=me
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["state_perform"] == "submitted"

    assert client.post(f"{url}/perform/approve", headers=approver).status_code == 200
    removed = client.delete(f"{url}/practices/{practice_id}", headers=me)
    assert removed.status_code == 200, removed.text
    assert removed.json()["state_perform"] == "submitted"


def test_an_employee_cannot_touch_a_colleagues_training(
    client, db, hr_admin_headers, seeded_company
):
    me, _u, _mine = _plain(client, db, seeded_company)
    record, _e = _handson(client, db, hr_admin_headers, seeded_company.id)
    session, _e2 = _session(client, db, hr_admin_headers, seeded_company.id)
    curriculum, _e3 = _curriculum(client, db, hr_admin_headers, seeded_company.id)
    for method, url in (
        ("put", f"/hr/handson/{record['id']}"),
        ("delete", f"/hr/handson/{record['id']}"),
        ("put", f"/hr/sessions/{session['id']}"),
        ("delete", f"/hr/sessions/{session['id']}"),
        ("put", f"/hr/curriculum/{curriculum['id']}"),
        ("delete", f"/hr/curriculum/{curriculum['id']}"),
        ("post", f"/hr/curriculum/{curriculum['id']}/sessions"),
    ):
        kwargs = {} if method == "delete" else {"json": {"session_date": "2026-01-15"}}
        resp = getattr(client, method)(url, headers=me, **kwargs)
        assert resp.status_code == 403, (method, url, resp.text)


def test_an_employee_edits_and_deletes_their_own_session(
    client, db, hr_admin_headers, seeded_company
):
    me, _u, mine = _plain(client, db, seeded_company)
    approver = _approver(client, db, seeded_company)
    created = client.post(
        f"/hr/employees/{mine.id}/sessions",
        json={"training_id": _training(client, hr_admin_headers)},
        headers=me,
    )
    assert created.status_code == 201, created.text
    url = f"/hr/sessions/{created.json()['id']}"
    assert client.post(f"{url}/reviewed", headers=approver).status_code == 200

    assert client.delete(url, headers=me).status_code == 409
    edited = client.put(url, json={"trainer_name": "Dr. Mensah"}, headers=me)
    assert edited.status_code == 200, edited.text
    assert edited.json()["state"] == "submitted"
    assert edited.json()["reviewer"] is None
    assert client.delete(url, headers=me).status_code == 204


def test_an_employee_keeps_their_own_curriculum(
    client, db, hr_admin_headers, seeded_company
):
    me, _u, mine = _plain(client, db, seeded_company)
    approver = _approver(client, db, seeded_company)
    created = client.post(
        f"/hr/employees/{mine.id}/curriculum",
        json={
            "skill_id": _curriculum_skill(client, hr_admin_headers),
            "trainer_id": str(_user(db, seeded_company.id).id),
        },
        headers=me,
    )
    assert created.status_code == 201, created.text
    url = f"/hr/curriculum/{created.json()['id']}"

    added = client.post(
        f"{url}/sessions", json={"session_date": "2026-01-15"}, headers=me
    )
    assert added.status_code == 201, added.text
    session_id = added.json()["sessions"][0]["id"]
    assert client.post(f"{url}/perform/approve", headers=approver).status_code == 200

    assert client.delete(url, headers=me).status_code == 409
    edited = client.put(
        f"{url}/sessions/{session_id}", json={"comment": "Observed"}, headers=me
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["state_perform"] == "submitted"
    assert client.delete(url, headers=me).status_code == 204


def test_a_training_admin_still_deletes_an_approved_row(
    client, db, hr_admin_headers, seeded_company
):
    approver = _approver(client, db, seeded_company)
    record, _e = _handson(client, db, hr_admin_headers, seeded_company.id)
    url = f"/hr/handson/{record['id']}"
    assert client.post(f"{url}/perform/approve", headers=approver).status_code == 200
    assert client.delete(url, headers=hr_admin_headers).status_code == 204


def test_edit_profile_on_your_own_record_saves_personal_details_only(
    client, db, seeded_company
):
    me, _u, mine = _plain(client, db, seeded_company)
    # The form sends every field; the unchanged ones don't count.
    form = {
        "first_name": mine.first_name,
        "last_name": mine.last_name,
        "job_title": None,
        "employment_type": "full_time",
        "status": "active",
        "department_id": None,
        "notes": "Ten years in toxicology.",
        "nationality": "Ghanaian",
        "max_daily_hours": "8.00",
        "max_weekly_hours": "40.00",
    }
    saved = client.put(f"/hr/employees/{mine.id}", json=form, headers=me)
    assert saved.status_code == 200, saved.text
    assert saved.json()["notes"] == "Ten years in toxicology."
    assert saved.json()["nationality"] == "Ghanaian"

    renamed = client.put(
        f"/hr/employees/{mine.id}", json={**form, "first_name": "Other"}, headers=me
    )
    assert renamed.status_code == 403, renamed.text
