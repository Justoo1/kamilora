"""Pagination of the numerical table.

The table renders one row per *timestamp*, with a column per metric. It used to
be paginated over the underlying readings instead, which was wrong in two ways
that compounded — both of them found on live production data, neither caught by
any test, because the endpoint had none at all:

1. ``total`` counted readings while the page rendered timestamps. A logger
   sampling three metrics reported three times as many rows as the reader could
   ever reach: "Showing 1–50 of 288" printed above seventeen rows.

2. A LIMIT landing inside a timestamp split it across the page boundary. The
   instant appeared on **both** pages, each time carrying only the metrics that
   fell on that side, with nothing marking either row as partial. At the
   shipped page size of 50 that happened on every boundary for any logger whose
   metric count does not divide 50 — which was 14,962 of the 16,023 timestamps
   recorded in the two days before it was noticed.

Both are the kind of defect that is invisible from inside: every page looks
plausible, the numbers are all real, and only a reader who cross-checks two
pages against each other can tell. On a GLP record that is the worst shape a
bug can have.

The regression is pinned with **three metrics and a page size that does not
divide them**, because any even split hides the bug — which is exactly why it
survived in a fleet where some loggers report two.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from api.v1.environmental.domain.enums import Metric
from api.v1.environmental.models import Reading

BASE = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

#: Deliberately co-prime with every page size used below.
METRICS = (Metric.temperature, Metric.relative_humidity, Metric.light_intensity)
TIMESTAMP_COUNT = 10


@pytest.fixture
def device_with_three_metrics(db, seeded_company, make_device):
    """One logger, ten instants, three metrics at each — 30 readings."""
    device = make_device(seeded_company.id, serial="TABLEPAGE1")
    for i in range(TIMESTAMP_COUNT):
        for metric in METRICS:
            db.add(
                Reading(
                    company_id=seeded_company.id,
                    device_id=device.id,
                    sensor_sn="",
                    metric=metric,
                    reading_at=BASE + timedelta(minutes=5 * i),
                    value=20.0 + i,
                )
            )
    db.commit()
    yield device
    db.query(Reading).filter(Reading.device_id == device.id).delete(
        synchronize_session=False
    )
    db.commit()


def _page(client, headers, device, *, page: int, size: int):
    response = client.get(
        "/environmental/readings/table",
        headers=headers,
        params={
            "device_id": str(device.id),
            "date_from": BASE.isoformat(),
            "date_to": (BASE + timedelta(hours=2)).isoformat(),
            "page": page,
            "size": size,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_total_counts_rows_the_reader_sees_not_readings(
    client, device_with_three_metrics, env_viewer_headers
):
    """``total`` is timestamps, not readings.

    30 readings across 10 instants must report 10, not 30 — otherwise the pager
    offers pages that do not exist and the "of N" is three times the truth.
    """
    body = _page(client, env_viewer_headers, device_with_three_metrics, page=1, size=50)

    assert body["total"] == TIMESTAMP_COUNT
    assert body["pages"] == 1
    assert len(body["items"]) == TIMESTAMP_COUNT


@pytest.mark.parametrize("size", [4, 7])
def test_no_timestamp_is_split_across_a_page_boundary(
    client, device_with_three_metrics, env_viewer_headers, size
):
    """The load-bearing one.

    Page sizes chosen so ``size % 3 != 0`` — an even split would pass against
    the broken implementation too, which is how this shipped.
    """
    seen: dict[str, set[str]] = {}
    pages = (TIMESTAMP_COUNT + size - 1) // size

    for page in range(1, pages + 1):
        body = _page(
            client, env_viewer_headers, device_with_three_metrics, page=page, size=size
        )
        for row in body["items"]:
            at = row["reading_at"]
            assert at not in seen, (
                f"timestamp {at} appeared on more than one page — it was split "
                f"across the boundary and renders twice, each time missing the "
                f"metrics that fell on the other side"
            )
            seen[at] = set(row["measurements"])

    assert len(seen) == TIMESTAMP_COUNT, "paging must visit every instant exactly once"


@pytest.mark.parametrize("size", [4, 7])
def test_every_row_carries_all_of_its_metrics(
    client, device_with_three_metrics, env_viewer_headers, size
):
    """A partial row is worse than a missing one: nothing on screen says the
    blank columns are an artefact of where the page happened to end."""
    pages = (TIMESTAMP_COUNT + size - 1) // size
    expected = {m.value for m in METRICS}

    for page in range(1, pages + 1):
        body = _page(
            client, env_viewer_headers, device_with_three_metrics, page=page, size=size
        )
        for row in body["items"]:
            assert set(row["measurements"]) == expected, (
                f"row at {row['reading_at']} is missing "
                f"{expected - set(row['measurements'])}"
            )


def test_rows_stay_newest_first_across_pages(
    client, device_with_three_metrics, env_viewer_headers
):
    """Ordering is part of the contract — the table answers "what is it doing
    now", so the newest instant is the first row of the first page."""
    size = 4
    collected: list[str] = []
    for page in range(1, 4):
        body = _page(
            client, env_viewer_headers, device_with_three_metrics, page=page, size=size
        )
        collected.extend(row["reading_at"] for row in body["items"])

    assert collected == sorted(collected, reverse=True)
    assert len(collected) == TIMESTAMP_COUNT


def test_a_metric_filter_narrows_rows_not_just_columns(
    client, device_with_three_metrics, env_viewer_headers
):
    """Filtering to one metric must still return whole rows for that metric,
    and the total must still count instants."""
    response = client.get(
        "/environmental/readings/table",
        headers=env_viewer_headers,
        params={
            "device_id": str(device_with_three_metrics.id),
            "date_from": BASE.isoformat(),
            "date_to": (BASE + timedelta(hours=2)).isoformat(),
            "metric": [Metric.temperature.value],
            "size": 50,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == TIMESTAMP_COUNT
    for row in body["items"]:
        assert set(row["measurements"]) == {Metric.temperature.value}
