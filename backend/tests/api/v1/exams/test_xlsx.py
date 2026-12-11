"""The score sheet in Excel: export, check and import, and what an import
refuses."""

import io

from openpyxl import Workbook, load_workbook

from .conftest import E, get_sheet, mark, new_assessment, save_scores, thread

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _params(world, subject="Mathematics"):
    return {"class_subject_id": world["cs"][subject], "term_id": world["term"]}


def _export(client, headers, world):
    r = client.get(f"{E}/sheet/export", headers=headers, params=_params(world))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith(XLSX)
    assert (
        "scores-primary-3a-mathematics-term-2.xlsx" in r.headers["content-disposition"]
    )
    return load_workbook(io.BytesIO(r.content))


def _bytes(book):
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


def _send(client, headers, world, content, *, check=False, filename="scores.xlsx"):
    path = f"{E}/sheet/import/check" if check else f"{E}/sheet/import"
    return client.post(
        path,
        headers=headers,
        params=_params(world),
        files={"file": (filename, content, XLSX)},
    )


def _row_of(ws, number):
    for row in range(5, ws.max_row + 1):
        if ws.cell(row, 1).value == number:
            return row
    raise AssertionError(number)


def test_round_trip(client, exm_manager, world):
    h = exm_manager["headers"]
    maths, term, kids = world["cs"]["Mathematics"], world["term"], world["kids"]
    t = new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    x = new_assessment(client, h, maths, term, "End of term exam", "Exam", 100)
    save_scores(
        client,
        h,
        maths,
        term,
        [
            mark(t, kids["Kofi"], 12.5, remark="Late"),
            mark(t, kids["Ama"], status="absent"),
        ],
    )
    book = _export(client, h, world)
    ws = book["Scores"]
    assert ws.cell(1, 1).value == "Primary 3A · Mathematics · Term 2 2025/26"
    assert [ws.cell(3, c).value for c in range(1, 5)] == [
        "Student number",
        "Student name",
        "Test 1 (/20)",
        "Exam (/100)",
    ]
    assert ws.cell(4, 1).value == "ids" and ws.row_dimensions[4].hidden
    assert ws.cell(4, 3).value == t["id"]
    kofi_row = _row_of(ws, kids["Kofi"]["student_number"])
    ama_row = _row_of(ws, kids["Ama"]["student_number"])
    yaw_row = _row_of(ws, kids["Yaw"]["student_number"])
    assert ws.cell(kofi_row, 3).value == 12.5
    assert ws.cell(ama_row, 3).value == "ABS"

    # Fill it in: exam marks, Yaw exempt from the test, Ama's ABS left as is.
    ws.cell(kofi_row, 4, 64)
    ws.cell(ama_row, 4, "81.5")
    ws.cell(yaw_row, 3, "ex")
    ws.cell(yaw_row, 4, 40.25)
    content = _bytes(book)

    r = _send(client, h, world, content, check=True)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (
        out["total_rows"],
        out["updated"],
        out["unchanged"],
        out["error_count"],
    ) == (
        3,
        3,
        0,
        0,
    )
    yaw = next(row for row in out["rows"] if row["label"] == "Yaw Boateng")
    assert yaw["changes"] == ["Test 1: — → Exempt", "Exam: — → 40.25"]
    # The check wrote nothing.
    sheet = get_sheet(client, h, maths, term)
    assert all(x["id"] not in s["scores"] for s in sheet["students"])

    r = _send(client, h, world, content, filename="p3a maths.xlsx")
    assert r.status_code == 200 and r.json()["updated"] == 3
    by = {
        s["full_name"]: s["scores"]
        for s in get_sheet(client, h, maths, term)["students"]
    }
    assert by["Kofi Mensah"][x["id"]]["score"] == 64.0
    assert by["Kofi Mensah"][t["id"]] == {
        "status": "scored",
        "score": 12.5,
        "remark": "Late",
    }
    assert by["Ama Owusu"][x["id"]]["score"] == 81.5
    assert by["Yaw Boateng"][t["id"]]["status"] == "exempt"
    assert by["Yaw Boateng"][x["id"]]["score"] == 40.25
    assert "Scores imported from p3a maths.xlsx (Exam):" in thread(
        client, h, "exm_assessments", x["id"]
    )

    # The same file again changes nothing.
    r = _send(client, h, world, content)
    assert r.json()["updated"] == 0 and r.json()["unchanged"] == 3


def test_row_errors_are_skipped_and_others_saved(client, exm_manager, world):
    h = exm_manager["headers"]
    maths, term, kids = world["cs"]["Mathematics"], world["term"], world["kids"]
    t = new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    book = _export(client, h, world)
    ws = book["Scores"]
    ws.cell(_row_of(ws, kids["Kofi"]["student_number"]), 3, 25)
    ws.cell(_row_of(ws, kids["Ama"]["student_number"]), 3, "twelve")
    ws.cell(_row_of(ws, kids["Yaw"]["student_number"]), 3, 7)
    extra = ws.max_row + 1
    ws.cell(extra, 1, "STU99999")
    ws.cell(extra, 3, 5)
    ws.cell(extra + 1, 1, kids["Yaw"]["student_number"])
    ws.cell(extra + 1, 3, 8)
    ws.cell(extra + 2, 3, 4)  # no student number
    r = _send(client, h, world, _bytes(book))
    assert r.status_code == 200, r.text
    out = r.json()
    errors = {row["row_number"]: row["errors"] for row in out["rows"] if row["errors"]}
    flat = " | ".join(e for errs in errors.values() for e in errs)
    assert "Test 1: 25 is above the most marks (20)." in flat
    assert "Test 1: 'twelve' is not a mark, ABS or EX." in flat
    assert (
        "No student numbered STU99999 takes Mathematics in Primary 3A this term."
        in flat
    )
    assert f"Student {kids['Yaw']['student_number']} is listed twice." in flat
    assert "Student number is missing." in flat
    assert out["updated"] == 1
    by = {
        s["full_name"]: s["scores"]
        for s in get_sheet(client, h, maths, term)["students"]
    }
    assert by["Yaw Boateng"][t["id"]]["score"] == 7.0
    assert t["id"] not in by["Kofi Mensah"] and t["id"] not in by["Ama Owusu"]


def test_decimals_and_negatives(client, exm_manager, world):
    h = exm_manager["headers"]
    maths, term, kids = world["cs"]["Mathematics"], world["term"], world["kids"]
    new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    book = _export(client, h, world)
    ws = book["Scores"]
    ws.cell(_row_of(ws, kids["Kofi"]["student_number"]), 3, 12.345)
    ws.cell(_row_of(ws, kids["Ama"]["student_number"]), 3, -2)
    ws.cell(_row_of(ws, kids["Yaw"]["student_number"]), 3, 12.3)  # float noise is fine
    out = _send(client, h, world, _bytes(book), check=True).json()
    flat = " | ".join(e for row in out["rows"] for e in row["errors"])
    assert "Test 1: '12.345' has more than 2 decimal places." in flat
    assert "Test 1: a mark can't be negative." in flat
    yaw = next(row for row in out["rows"] if row["label"] == "Yaw Boateng")
    assert yaw["action"] == "update" and yaw["changes"] == ["Test 1: — → 12.3"]


def test_file_problems(client, exm_manager, world):
    h = exm_manager["headers"]
    maths, term = world["cs"]["Mathematics"], world["term"]
    new_assessment(client, h, maths, term, "Class test", "Test 1", 20)

    r = _send(client, h, world, b"not a workbook")
    assert r.status_code == 422 and "couldn't be read" in r.text
    r = _send(client, h, world, b"a,b", filename="scores.csv")
    assert r.status_code == 422 and ".xlsx" in r.text

    book = Workbook()
    book.active.append(["Name", "Test 1"])
    out = _send(client, h, world, _bytes(book)).json()
    assert out["file_errors"] == ["The file has no 'Student number' heading row."]

    # A column that isn't one of this sheet's assessments: nothing is written.
    book = _export(client, h, world)
    ws = book["Scores"]
    ws.cell(3, 4, "Homework 9 (/10)")
    ws.cell(4, 4, None)
    ws.cell(5, 3, 10)
    out = _send(client, h, world, _bytes(book)).json()
    assert out["file_errors"] == [
        "Column 'Homework 9 (/10)' is not an assessment of this subject and term."
    ]
    assert out["updated"] == 0
    sheet = get_sheet(client, h, maths, term)
    assert all(not s["scores"] for s in sheet["students"])


def test_columns_found_by_heading_without_the_ids_row(client, exm_manager, world):
    h = exm_manager["headers"]
    maths, term, kids = world["cs"]["Mathematics"], world["term"], world["kids"]
    t = new_assessment(client, h, maths, term, "Class test", "Test 1", 20)
    book = Workbook()
    ws = book.active
    ws.title = "Scores"
    ws.append(["Student number", "Student name", "test 1"])
    ws.append([kids["Kofi"]["student_number"], "Kofi", 11])
    out = _send(client, h, world, _bytes(book)).json()
    assert out["updated"] == 1 and out["file_errors"] == []
    by = {
        s["full_name"]: s["scores"]
        for s in get_sheet(client, h, maths, term)["students"]
    }
    assert by["Kofi Mensah"][t["id"]]["score"] == 11.0


def test_import_follows_the_teacher_rule(client, exm_manager, english_teacher, world):
    new_assessment(
        client,
        exm_manager["headers"],
        world["cs"]["Mathematics"],
        world["term"],
        "Class test",
        "T",
        20,
    )
    content = _bytes(_export(client, exm_manager["headers"], world))
    r = _send(client, english_teacher["headers"], world, content, check=True)
    assert r.status_code == 403
    assert "You can only work on the subjects you teach." in r.text
