"""Writing vendor readings into ``env_readings``.

This module is one function and it is the most important one in the module.

The live microservice did the equivalent as a loop of ``session.add()`` inside
a single ``commit()`` with ``except: rollback()``. It had the right unique
constraint, and that was precisely the problem: polling a 5-minute window every
2 minutes guarantees overlap, the overlap raised ``IntegrityError``, and the
rollback discarded **the whole batch including the genuinely new rows**. So
after its first overlapping tick it was not duplicating data — it was silently
losing it, forever, and printing "Error saving data" to a console nobody read.

``INSERT ... ON CONFLICT DO NOTHING`` fixes that and buys idempotency, which is
what in turn lets the poll deliberately re-read a 15-minute overlap to catch
late-arriving samples. The two decisions only work together.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..domain.enums import ReadingSource
from ..models import Reading
from .hobolink import VendorReading

#: Rows per INSERT. Postgres handles far more, but a bounded statement keeps a
#: backfill's memory flat and makes partial progress real when one chunk fails.
INSERT_CHUNK = 2_000

#: The columns of ``uq_env_readings_natural``, in its order. Postgres infers the
#: index from these, so they must stay in step with the Index declaration in
#: models.py — which is why they are named once here rather than inline.
_NATURAL_KEY = ("company_id", "device_id", "metric", "reading_at", "sensor_sn")


class IngestResult:
    """What one upsert actually did.

    ``skipped`` is the count the natural key rejected. Reporting it is what
    lets an operator tell "this window overlapped data we already had" from
    "this did nothing" — two outcomes the legacy reported identically.
    """

    __slots__ = ("inserted", "skipped", "latest_by_serial")

    def __init__(self) -> None:
        self.inserted = 0
        self.skipped = 0
        #: serial_number -> newest reading_at seen, for advancing watermarks.
        self.latest_by_serial: dict[str, datetime] = {}

    @property
    def total(self) -> int:
        return self.inserted + self.skipped

    def as_dict(self) -> dict:
        return {"inserted": self.inserted, "skipped": self.skipped}


def upsert_readings(
    db: Session,
    *,
    company_id: UUID,
    device_ids_by_serial: dict[str, UUID],
    readings: list[VendorReading],
    source: ReadingSource = ReadingSource.live,
) -> IngestResult:
    """Insert ``readings``, skipping any that already exist.

    ``device_ids_by_serial`` maps the vendor's logger serial onto our device
    row. A reading for a serial we do not know is dropped rather than inserted
    against a guessed device — the caller batches by device, so an unknown
    serial means the vendor returned something we did not ask for.

    Caller commits. This function deliberately does not, so the alarm evaluator
    can run against the rows just written inside the same transaction.
    """
    result = IngestResult()
    if not readings:
        return result

    rows: list[dict] = []
    for reading in readings:
        device_id = device_ids_by_serial.get(reading.logger_sn)
        if device_id is None:
            continue
        rows.append(
            {
                "id": uuid4(),
                "company_id": company_id,
                "device_id": device_id,
                "sensor_sn": reading.sensor_sn,
                "metric": reading.metric,
                "reading_at": reading.reading_at,
                "value": reading.value,
                "source": source,
            }
        )
        previous = result.latest_by_serial.get(reading.logger_sn)
        if previous is None or reading.reading_at > previous:
            result.latest_by_serial[reading.logger_sn] = reading.reading_at

    if not rows:
        return result

    for start in range(0, len(rows), INSERT_CHUNK):
        chunk = rows[start : start + INSERT_CHUNK]
        # A single statement, not a row-per-INSERT loop: one round trip, and
        # the conflict is resolved by the database rather than by an exception
        # that takes the batch down with it.
        #
        # `index_elements`, not `constraint=`: the natural key is declared as a
        # unique INDEX, and Postgres only accepts ON CONFLICT ON CONSTRAINT for
        # an actual constraint. Naming the columns makes Postgres infer the
        # index instead, which is the supported way to target one.
        stmt = pg_insert(Reading.__table__).values(chunk)
        stmt = stmt.on_conflict_do_nothing(index_elements=_NATURAL_KEY)
        # RETURNING, not rowcount. ON CONFLICT DO NOTHING emits a row here only
        # for rows it actually inserted, which is exactly the number we want.
        # `rowcount` on a multi-VALUES insert reports the statement's row count
        # rather than the affected one, so it reads as "all inserted" even when
        # every row was skipped — which would make the skip metric, and the
        # backfill's rows_skipped column, quietly meaningless.
        inserted = len(db.execute(stmt.returning(Reading.__table__.c.id)).fetchall())
        result.inserted += inserted
        result.skipped += len(chunk) - inserted

    return result


def dedupe_in_batch(readings: list[VendorReading]) -> list[VendorReading]:
    """Collapse rows that share a natural key within one payload.

    ``ON CONFLICT`` resolves a clash against rows already committed, but
    Postgres rejects a single INSERT that names the same key twice
    ("ON CONFLICT DO UPDATE command cannot affect row a second time" — and for
    DO NOTHING, the duplicate simply makes the statement's intent ambiguous).
    Vendors do occasionally repeat a sample inside one response, so the batch
    has to be clean before it reaches the database.

    Last occurrence wins, which matches the vendor's own ordering convention.
    """
    seen: dict[tuple, VendorReading] = {}
    for reading in readings:
        key = (
            reading.logger_sn,
            reading.metric,
            reading.reading_at,
            reading.sensor_sn,
        )
        seen[key] = reading
    return list(seen.values())
