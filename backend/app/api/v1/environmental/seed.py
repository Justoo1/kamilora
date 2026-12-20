"""Default thresholds.

Seeded per company, only where that company has no threshold for the metric at
all — so an edited limit is never reverted by a restart.

The figures are the macroenvironment ranges from the *Guide for the Care and
Use of Laboratory Animals*, 8th ed., for common laboratory rodents. They are a
starting point, not this facility's SOP: confirm them with the facility manager
before relying on the alarms. Because they are seeds, correcting one is a
configuration change rather than a migration.

Light intensity and air velocity are deliberately **not** seeded. A sensible
default for either depends on the photoperiod and the cage type, and a wrong
one produces confidently wrong alarms — worse than none, because it trains
people to dismiss the channel. Configure those per room.

For light intensity that is not the whole story, and the gap is structural
rather than a matter of configuration: ``Threshold`` is a static min/max band
with no time-of-day dimension, so a **light cycle cannot be expressed here at
all** — not by seeding one and not by an administrator creating one. Light
cycle is a controlled macroenvironment parameter under the same *Guide* the
bands below come from. See ``docs/ENVIRONMENTAL_PHOTOPERIOD_DESIGN.md``; delete
this paragraph when that lands.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from core.loggers import logger

from .domain.enums import AlarmSeverity, Metric, ThresholdScope
from .models import Threshold

#: metric -> (name, min, max, hysteresis, debounce minutes, severity)
DEFAULT_THRESHOLDS: dict[
    Metric, tuple[str, float, float, float, int, AlarmSeverity]
] = {
    Metric.temperature: (
        "Rodent housing temperature",
        20.0,
        26.0,
        0.5,
        15,
        AlarmSeverity.critical,
    ),
    Metric.relative_humidity: (
        "Rodent housing humidity",
        30.0,
        70.0,
        2.0,
        30,
        # Humidity drifts slowly and tolerates a wider excursion than
        # temperature before it threatens an animal, so it warns rather than
        # pages. The debounce is longer for the same reason.
        AlarmSeverity.warning,
    ),
}


def seed_environmental_defaults(db: Session) -> None:
    created = 0
    for (company_id,) in db.query(Company.id).all():
        created += seed_environmental_for_company(db, company_id, commit=False)
    if created:
        db.commit()
        logger.info("environmental: seeded %s default threshold(s)", created)


def seed_environmental_for_company(db: Session, company_id, *, commit=True) -> int:
    """One company's default alarm thresholds (idempotent)."""
    created = 0
    if True:
        for metric, (
            name,
            minimum,
            maximum,
            hysteresis,
            debounce,
            severity,
        ) in DEFAULT_THRESHOLDS.items():
            exists = (
                db.query(Threshold.id)
                .filter(
                    Threshold.company_id == company_id,
                    Threshold.metric == metric,
                    Threshold.scope == ThresholdScope.company,
                )
                .first()
            )
            if exists is not None:
                continue

            db.add(
                Threshold(
                    company_id=company_id,
                    name=name,
                    metric=metric,
                    scope=ThresholdScope.company,
                    min_value=minimum,
                    max_value=maximum,
                    hysteresis=hysteresis,
                    min_duration_minutes=debounce,
                    renotify_after_minutes=240,
                    severity=severity,
                    is_active=True,
                )
            )
            created += 1
    if created and commit:
        db.commit()
    return created
