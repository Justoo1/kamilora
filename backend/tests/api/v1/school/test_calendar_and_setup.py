"""Academic years, terms, grade levels, subjects, programmes, teachers, and
who may change them."""

from .conftest import S, post


def _year(client, headers, name, start, end, status=201, **extra):
    return post(
        client,
        headers,
        "/academic-years",
        {"name": name, "start_date": start, "end_date": end, **extra},
        status=status,
    )


# ── Permissions ───────────────────────────────────────────────────────────────


def test_only_configure_sets_up_years_and_a_viewer_reads(
    client, manager, viewer, registrar, outsider
):
    _year(
        client, registrar["headers"], "2025/26", "2025-09-01", "2026-07-31", status=403
    )
    year = _year(client, manager["headers"], "2025/26", "2025-09-01", "2026-07-31")
    r = client.get(f"{S}/academic-years", headers=viewer["headers"])
    assert r.status_code == 200
    assert [y["id"] for y in r.json()] == [year["id"]]
    assert (
        client.get(f"{S}/academic-years", headers=outsider["headers"]).status_code
        == 403
    )


# ── Years and terms ───────────────────────────────────────────────────────────


def test_year_dates_names_and_overlaps(client, manager):
    h = manager["headers"]
    _year(client, h, "2025/26", "2025-09-01", "2026-07-31")
    r = client.post(
        f"{S}/academic-years",
        headers=h,
        json={"name": "2026/27", "start_date": "2026-07-01", "end_date": "2027-07-31"},
    )
    assert r.status_code == 409
    assert "overlap the academic year 2025/26" in r.text
    r = client.post(
        f"{S}/academic-years",
        headers=h,
        json={
            "name": " 2025/26 ",
            "start_date": "2030-09-01",
            "end_date": "2031-07-31",
        },
    )
    assert r.status_code == 409, "same name ignoring spaces"
    r = client.post(
        f"{S}/academic-years",
        headers=h,
        json={
            "name": "Backwards",
            "start_date": "2032-09-01",
            "end_date": "2032-01-01",
        },
    )
    assert r.status_code == 422
    assert "end_date" in r.text


def test_terms_must_fit_the_year_and_not_overlap(client, manager):
    h = manager["headers"]
    base = {"name": "2025/26", "start_date": "2025-09-01", "end_date": "2026-07-31"}
    outside = [
        {
            "name": "T1",
            "sequence": 1,
            "start_date": "2025-08-01",
            "end_date": "2025-12-01",
        }
    ]
    r = client.post(f"{S}/academic-years", headers=h, json={**base, "terms": outside})
    assert r.status_code == 422 and "within the academic year" in r.text
    overlapping = [
        {
            "name": "T1",
            "sequence": 1,
            "start_date": "2025-09-01",
            "end_date": "2025-12-20",
        },
        {
            "name": "T2",
            "sequence": 2,
            "start_date": "2025-12-15",
            "end_date": "2026-03-01",
        },
    ]
    r = client.post(
        f"{S}/academic-years", headers=h, json={**base, "terms": overlapping}
    )
    assert r.status_code == 422 and "overlap" in r.text


def test_terms_can_swap_numbers_in_one_save(client, manager):
    h = manager["headers"]
    year = _year(
        client,
        h,
        "2025/26",
        "2025-09-01",
        "2026-07-31",
        terms=[
            {
                "name": "First",
                "sequence": 1,
                "start_date": "2025-09-01",
                "end_date": "2025-12-15",
            },
            {
                "name": "Second",
                "sequence": 2,
                "start_date": "2026-01-05",
                "end_date": "2026-04-01",
            },
        ],
    )
    first, second = year["terms"]
    r = client.patch(
        f"{S}/academic-years/{year['id']}",
        headers=h,
        json={
            "terms": [
                {
                    **{k: first[k] for k in ("id", "start_date", "end_date")},
                    "name": "Second",
                    "sequence": 2,
                },
                {
                    **{k: second[k] for k in ("id", "start_date", "end_date")},
                    "name": "First",
                    "sequence": 1,
                },
            ]
        },
    )
    assert r.status_code == 200, r.text
    by_id = {t["id"]: t for t in r.json()["terms"]}
    assert by_id[first["id"]]["sequence"] == 2 and by_id[second["id"]]["sequence"] == 1


def test_one_current_year_and_term(client, manager):
    h = manager["headers"]
    a = _year(
        client,
        h,
        "A",
        "2025-09-01",
        "2026-07-31",
        is_current=True,
        terms=[
            {
                "name": "T1",
                "sequence": 1,
                "start_date": "2025-09-01",
                "end_date": "2025-12-15",
            }
        ],
    )
    b = _year(
        client,
        h,
        "B",
        "2026-09-01",
        "2027-07-31",
        terms=[
            {
                "name": "T1",
                "sequence": 1,
                "start_date": "2026-09-01",
                "end_date": "2026-12-15",
            }
        ],
    )
    post(client, h, f"/terms/{a['terms'][0]['id']}/set-current", {}, status=200)
    post(client, h, f"/terms/{b['terms'][0]['id']}/set-current", {}, status=200)
    years = {y["name"]: y for y in client.get(f"{S}/academic-years", headers=h).json()}
    assert years["B"]["is_current"] and not years["A"]["is_current"]
    assert (
        years["B"]["terms"][0]["is_current"]
        and not years["A"]["terms"][0]["is_current"]
    )


def test_a_year_with_classes_is_not_deleted(client, manager, setup):
    r = client.delete(
        f"{S}/academic-years/{setup['this_year']['id']}", headers=manager["headers"]
    )
    assert r.status_code == 409
    assert "class" in r.json()["message"]


# ── Curriculum ────────────────────────────────────────────────────────────────


def test_subject_codes_are_cleaned_and_unique(client, manager):
    h = manager["headers"]
    s = post(client, h, "/subjects", {"name": "Mathematics", "code": " math-1 "})
    assert s["code"] == "MATH-1"
    r = client.post(
        f"{S}/subjects", headers=h, json={"name": "Maths again", "code": "math-1"}
    )
    assert r.status_code == 409
    r = client.post(
        f"{S}/subjects", headers=h, json={"name": "mathematics", "code": "M2"}
    )
    assert r.status_code == 409, "names are unique ignoring case"
    r = client.post(f"{S}/subjects", headers=h, json={"name": "Bad", "code": "A B"})
    assert r.status_code == 422


def test_active_grade_levels_each_have_their_own_order(client, manager):
    """Promotion goes to the next active level by order: two at one number
    would skip one of them."""
    h = manager["headers"]
    p1 = post(client, h, "/grade-levels", {"name": "Primary 1", "sequence": 10})
    r = client.post(
        f"{S}/grade-levels", headers=h, json={"name": "Primary 2", "sequence": 10}
    )
    assert r.status_code == 422
    assert r.json()["details"]["fields"]["sequence"].startswith(
        "Order 10 is already used by Primary 1"
    )
    # An inactive level doesn't count, until it is made active again.
    old = post(
        client,
        h,
        "/grade-levels",
        {"name": "Class 1", "sequence": 10, "is_active": False},
    )
    r = client.patch(
        f"{S}/grade-levels/{old['id']}", headers=h, json={"is_active": True}
    )
    assert r.status_code == 422
    p2 = post(client, h, "/grade-levels", {"name": "Primary 2", "sequence": 20})
    r = client.patch(f"{S}/grade-levels/{p2['id']}", headers=h, json={"sequence": 10})
    assert r.status_code == 422
    # Renaming a level keeps its own number.
    r = client.patch(
        f"{S}/grade-levels/{p1['id']}", headers=h, json={"name": "Basic 1"}
    )
    assert r.status_code == 200


def test_subject_search_treats_percent_literally(client, manager):
    h = manager["headers"]
    post(client, h, "/subjects", {"name": "French", "code": "FRE"})
    post(client, h, "/subjects", {"name": "100% Reading", "code": "RDG"})
    r = client.get(f"{S}/subjects", headers=h, params={"q": "%"})
    assert [s["code"] for s in r.json()["items"]] == ["RDG"]


def test_programme_subjects_start_a_new_class(client, manager, setup):
    h = manager["headers"]
    maths = post(client, h, "/subjects", {"name": "Core Maths", "code": "CMATH"})
    physics = post(
        client, h, "/subjects", {"name": "Physics", "code": "PHY", "is_core": False}
    )
    prog = post(
        client,
        h,
        "/programmes",
        {
            "name": "General Science",
            "code": "SCI",
            "subject_ids": [maths["id"], physics["id"]],
        },
    )
    assert {s["name"] for s in prog["subjects"]} == {"Core Maths", "Physics"}
    cls = post(
        client,
        h,
        "/classes",
        {
            "name": "SHS 1 Science",
            "academic_year_id": setup["this_year"]["id"],
            "grade_level_id": setup["p4"]["id"],
            "programme_id": prog["id"],
        },
    )
    assert [r["subject"]["name"] for r in cls["subjects"]] == ["Core Maths", "Physics"]
    r = client.delete(f"{S}/subjects/{physics['id']}", headers=h)
    assert r.status_code == 409, "taught in a class"
    r = client.delete(f"{S}/programmes/{prog['id']}", headers=h)
    assert r.status_code == 409


def test_class_subjects_are_saved_whole_and_logged(client, manager, setup, employee):
    h = manager["headers"]
    teacher = post(
        client, h, "/teachers", {"employee_id": str(employee("Efua", "Owusu").id)}
    )
    eng = post(client, h, "/subjects", {"name": "English", "code": "ENG"})
    sci = post(client, h, "/subjects", {"name": "Science", "code": "SCI"})
    cls = setup["p3a"]
    r = client.put(
        f"{S}/classes/{cls['id']}/subjects",
        headers=h,
        json=[
            {
                "subject_id": eng["id"],
                "teacher_id": teacher["id"],
                "periods_per_week": 5,
            },
            {"subject_id": sci["id"]},
        ],
    )
    assert r.status_code == 200, r.text
    r = client.put(
        f"{S}/classes/{cls['id']}/subjects", headers=h, json=[{"subject_id": eng["id"]}]
    )
    assert [s["subject"]["name"] for s in r.json()["subjects"]] == ["English"]
    from .conftest import thread

    log = thread(client, h, "sch_classes", cls["id"])
    assert "Added English (Efua Owusu)" in log
    assert "Removed Science" in log
    assert "English teacher: Efua Owusu → no teacher" in log


# ── Teachers ──────────────────────────────────────────────────────────────────


def test_teachers_come_from_hr_and_keep_their_history(client, manager, setup, employee):
    h = manager["headers"]
    emp = employee("Yaw", "Boateng")
    teacher = post(client, h, "/teachers", {"employee_id": str(emp.id)})
    assert teacher["name"] == "Yaw Boateng"
    r = client.post(f"{S}/teachers", headers=h, json={"employee_id": str(emp.id)})
    assert r.status_code == 409
    options = client.get(
        f"{S}/teachers/employee-options", headers=h, params={"q": "Boateng"}
    ).json()
    assert options[0]["is_teacher"] is True

    r = client.patch(
        f"{S}/classes/{setup['p3a']['id']}",
        headers=h,
        json={"class_teacher_id": teacher["id"]},
    )
    assert r.status_code == 200
    assert r.json()["class_teacher"]["name"] == "Yaw Boateng"
    r = client.delete(f"{S}/teachers/{teacher['id']}", headers=h)
    assert r.status_code == 409 and "inactive" in r.json()["message"]
    got = client.get(f"{S}/teachers/{teacher['id']}", headers=h).json()
    assert got["class_teacher_of"][0]["name"] == "Primary 3A"


# ── Profile and dashboard ─────────────────────────────────────────────────────


def test_profile_round_trip_and_dashboard(client, manager, viewer, setup):
    body = {
        "school_type": "Basic School",
        "school_code": "gh-001",
        "motto": "Knowledge is light",
        "region": "Greater Accra",
        "district": "Ga East",
        "established_year": 1998,
    }
    r = client.put(f"{S}/profile", headers=manager["headers"], json=body)
    assert r.status_code == 200 and r.json()["school_code"] == "GH-001"
    assert (
        client.put(f"{S}/profile", headers=viewer["headers"], json=body).status_code
        == 403
    )
    d = client.get(f"{S}/dashboard", headers=viewer["headers"]).json()
    assert d["current_year"]["name"] == "2025/26"
    assert d["class_count"] == 1


def test_school_days_default_to_weekdays_and_are_kept_in_order(client, manager):
    h = manager["headers"]
    assert client.get(f"{S}/profile", headers=h).json()["school_days"] == [
        0,
        1,
        2,
        3,
        4,
    ]
    r = client.put(f"{S}/profile", headers=h, json={"school_days": [5, 0, 2, 2]})
    assert r.status_code == 200 and r.json()["school_days"] == [0, 2, 5]
    r = client.put(f"{S}/profile", headers=h, json={"school_days": []})
    assert r.status_code == 422 and "at least one" in r.text
    r = client.put(f"{S}/profile", headers=h, json={"school_days": [7]})
    assert r.status_code == 422
