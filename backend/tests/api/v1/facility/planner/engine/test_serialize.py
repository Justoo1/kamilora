"""The stored model (JSON) round-trips exactly, for every invented test design."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from api.v1.facility.planner.engine.expand import schedule
from api.v1.facility.planner.engine.reader import read
from api.v1.facility.planner.engine.serialize import (
    library_from_rows,
    model_from_dict,
    model_to_dict,
)

HERE = Path(__file__).parent
ALL = sorted(
    p for p in (HERE / "synthetic").iterdir() if p.suffix in (".docx", ".html", ".txt")
)  # invented designs


@pytest.mark.parametrize("path", ALL, ids=lambda p: p.name)
def test_round_trip(path):
    data = (
        path.read_bytes()
        if path.suffix == ".docx"
        else path.read_text(encoding="utf-8")
    )
    m = read(data, path.name)[1]
    stored = json.loads(
        json.dumps(model_to_dict(m))
    )  # as it comes back from the database
    back = model_from_dict(stored)
    assert model_to_dict(back) == model_to_dict(m)
    a = [t.to_dict() for t in schedule(m, date(2027, 1, 11))]
    b = [t.to_dict() for t in schedule(back, date(2027, 1, 11))]
    assert a == b


def test_library_rows_override_defaults():
    lib = library_from_rows(
        [
            {
                "key": "body_weight",
                "name": "Body weights",
                "category": "measurement",
                "minutes": {"default": 9},
            },
            {
                "key": "telemetry",
                "name": "Telemetry",
                "category": "exam",
                "headings": ["telemetry"],
            },
        ]
    )
    assert lib.get("body_weight").minutes_for("rat") == 9
    assert lib.match_heading("TELEMETRY")[0].key == "telemetry"
    assert lib.get("mortality").name.startswith("Mortality")
