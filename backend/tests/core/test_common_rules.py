"""Shared fixes for the QA "common bugs across modules" list (2026-10-16)."""

from datetime import date
from types import SimpleNamespace

import pytest
from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy.exc import DataError, IntegrityError

from core.db import data_error_message, integrity_message, register_constraint_message
from core.exception_handlers import validation_error_content
from core.search import contains_pattern, escape_like
from core.sorting import parse_sort
from core.validators import (
    FieldValueError,
    check_date_order,
    clean_code,
    name_key,
    normalize_name,
)

# ── CB-15: LIKE metacharacters ──────────────────────────────────────────────


def test_escape_like_neutralises_wildcards():
    assert escape_like("50%_off\\") == "50\\%\\_off\\\\"
    assert contains_pattern("  % ") == "%\\%%"


# ── Sorting ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw, expected",
    [
        (None, (None, False)),
        ("", (None, False)),
        ("name", ("name", False)),
        ("-name", ("name", True)),
    ],
)
def test_parse_sort(raw, expected):
    assert parse_sort(raw) == expected


# ── CB-18: plain, field-level validation messages ───────────────────────────


class _Contract(BaseModel):
    title: str = Field(min_length=1, max_length=10)
    rate: float = Field(ge=0)
    hours: int
    start: date
    end: date

    @model_validator(mode="after")
    def _order(self):
        check_date_order(
            self.start,
            self.end,
            start_label="Start date",
            end_label="End date",
            end_field="end",
        )
        return self


def _errors(payload) -> dict:
    with pytest.raises(ValidationError) as caught:
        _Contract.model_validate(payload)
    errors = [{**e, "loc": ("body", *e["loc"])} for e in caught.value.errors()]
    return validation_error_content(errors)


def test_every_error_is_plain_and_filed_under_its_field():
    body = _errors(
        {"title": "x" * 11, "rate": -1, "hours": "abc", "start": "2026-01-02"}
    )
    fields = body["details"]["fields"]
    assert fields["title"] == "Title must be 10 characters or fewer."
    assert fields["rate"] == "Rate can't be negative."
    assert fields["hours"] == "Hours must be a number."
    assert fields["end"] == "End is required."
    # All of them at once, not one per submit.
    assert body["message"].count(".") >= 4
    assert "Input should" not in body["message"]


def test_model_level_rule_lands_under_the_named_field():
    body = _errors(
        {
            "title": "ok",
            "rate": 1,
            "hours": 1,
            "start": "2026-08-26",
            "end": "2026-08-25",
        }
    )
    assert body["details"]["fields"] == {
        "end": "End date must be on or after Start date."
    }
    assert body["message"] == "End date must be on or after Start date."


class _Batch(BaseModel):
    rows: list[_Contract]


def test_model_level_rule_on_a_row_lands_under_that_row():
    good = {"title": "ok", "rate": 1, "hours": 1, "start": "2026-08-26"}
    bad = {**good, "end": "2026-08-25"}
    with pytest.raises(ValidationError) as caught:
        _Batch.model_validate({"rows": [{**good, "end": "2026-08-27"}, bad]})
    errors = [{**e, "loc": ("body", *e["loc"])} for e in caught.value.errors()]
    body = validation_error_content(errors)
    assert body["details"]["fields"] == {
        "rows.1.end": "End date must be on or after Start date."
    }


def test_field_value_error_is_a_value_error():
    assert isinstance(FieldValueError("x", "y"), ValueError)


# ── CB-12 / CB-13: codes and names ──────────────────────────────────────────


def test_names_compare_ignoring_case_and_spaces():
    assert normalize_name("  Too   expensive ") == "Too expensive"
    assert name_key("Toxicology") == name_key(" toxicology  ")
    assert normalize_name("   ") is None


def test_codes_are_upper_and_restricted():
    assert clean_code(" qa_2-x ") == "QA_2-X"
    with pytest.raises(ValueError, match="letters, digits"):
        clean_code("zz qa2 type!@#")


# ── CB-19 / CB-07: database errors in words ─────────────────────────────────


def _integrity(sqlstate, detail="", constraint=None, column=None):
    orig = SimpleNamespace(
        sqlstate=sqlstate,
        diag=SimpleNamespace(
            constraint_name=constraint, message_detail=detail, column_name=column
        ),
    )
    return IntegrityError("stmt", {}, orig)  # type: ignore[arg-type]


def test_integrity_messages_name_the_cause():
    unique = _integrity(
        "23505", "Key (company_id, lower(code::text))=(x, zzb) already exists."
    )
    assert integrity_message(unique) == "That code is already used by another record."
    in_use = _integrity("23503", 'Key (id)=(1) is still referenced from table "x".')
    assert "can't be deleted" in integrity_message(in_use)
    assert (
        integrity_message(_integrity("23502", column="title")) == "Title is required."
    )


def test_registered_constraint_message_wins():
    register_constraint_message(
        "ck_test_dates", "Expiration must be on or after Date received."
    )
    exc = _integrity("23514", constraint="ck_test_dates")
    assert integrity_message(exc) == "Expiration must be on or after Date received."


def test_oversize_number_is_a_plain_message():
    exc = DataError("stmt", {}, SimpleNamespace(sqlstate="22003"))  # type: ignore[arg-type]
    assert data_error_message(exc) == "A number is too large for its field."


def test_a_field_named_body_keeps_its_key_and_label():
    content = validation_error_content(
        [{"type": "missing", "loc": ("body", "body"), "msg": "Field required"}]
    )
    assert content["details"]["fields"] == {"body": "Body is required."}


def test_number_bounds_read_without_float_noise():
    content = validation_error_content(
        [
            {
                "type": "less_than_equal",
                "loc": ("body", "min_value"),
                "msg": "x",
                "ctx": {"le": 1000000.0},
            }
        ]
    )
    assert content["message"] == "Min value must be 1000000 or less."
