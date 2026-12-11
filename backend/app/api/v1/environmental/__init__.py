"""Environmental monitoring — vivarium room conditions from Onset data loggers.

Replaces two legacy pieces that between them ran this facility's environmental
monitoring:

1. ``hobolink_device_data`` — an Odoo 14 addon whose ingestion was entirely
   dead (every ``ir.cron`` commented out, every vendor helper commented out,
   two cron methods that did not exist).
2. ``hobolink_ms`` — an 831-line FastAPI service on a Windows box, polling the
   vendor into its own Postgres database and serving two unauthenticated
   endpoints that Odoo read over plain HTTP.

The microservice existed because Odoo was too slow. That diagnosis was right
and the cure was mis-scoped: the Odoo poller re-fetched the *entire history
since a hardcoded 2022-11-11* every five minutes, into a table with no
uniqueness constraint. The ORM's per-row cost was a multiplier on a workload
that was already unbounded — the same loop in FastAPI would simply have been a
faster infinite loop.

So ingestion comes back in-house, bounded this time:

* a watermark per device, with a deliberate 15-minute re-read overlap;
* one ``INSERT ... ON CONFLICT DO NOTHING`` per poll, which makes the whole
  ingest idempotent and is what lets that overlap be safe;
* vendor calls batched (``loggers=`` takes a comma-separated list), so ~30
  loggers cost 3 requests rather than 30;
* all of it on a dedicated Celery queue with its own worker, so a vendor
  outage cannot starve the platform's other ``*/5`` beat tasks.

Read-side, nothing ships raw rows: ``/readings/series`` aggregates with
``date_bin`` to a server-chosen bucket, capped at 2000 points. A month of
5-minute data is ~8,640 samples per sensor and a chart is ~1,100 px wide.

Volume is ~35k rows/day ≈ 12.6M rows/year ≈ 2.4 GB/year including the index —
small enough that plain Postgres with one composite index answers the hot
query in under 10 ms. Revisit TimescaleDB or monthly RANGE partitioning only
above ~150M rows/year (sub-minute sampling, or 10x the loggers).

Retention
---------

**Readings are kept indefinitely. There is no purge task, and that is the
current policy rather than an oversight.**

Said plainly because the alternative misleads. A ``config`` constant named
``ENVIRONMENTAL_RETENTION_DAYS`` used to sit here defaulting to 2557 — 7 years,
GLP record retention — and nothing read it. A named retention policy that
nothing enforces reads, to anyone auditing this, as a policy that *is*
enforced; the constant has been removed for that reason.

Two things make indefinite retention the safe default rather than a deferral:

* 7 years is a **minimum**. Over-retaining satisfies it; purging on the day it
  expires is the only way to get this wrong.
* A purge cannot be written before the hourly rollup (``domain/buckets.py``,
  currently scaffolding only). Deleting raw rows with no covering aggregate
  destroys the only copy of what the instrument recorded.

At ~2.4 GB/year there is no operational pressure to decide sooner.

What was deliberately not carried over
--------------------------------------

Following the precedent in ``test_management/models.py``: an omission nobody
wrote down is indistinguishable from an oversight, and the next reader has to
open the Odoo source to find out which it was.

``event.data`` — InTemp's per-deployment alarm summary
    An Odoo model (``hobolink_device_data/models/event_data.py``) with a tree
    view, a form view and an "Event Data" menu gated by ``group_alarm_mail_user``.
    One row per InTemp *deployment*, holding ``deploymentName``,
    ``configurationDate``, ``batteryPercentage``, ``startDate``, ``stopDate``,
    and six counts/durations: ``numHighAlarms``, ``numLowAlarms``,
    ``numHighLowAlarms`` and their ``*DurationSeconds``.

    Not ported, and the historical rows are **not** migrated — they stay
    queryable in Odoo. Three reasons:

    * **It was not running.** Its only writer, ``save_intemp_event_data()``,
      had no ``ir.cron`` — the record is commented out — so rows only ever
      appeared if somebody invoked the method by hand. Check before relying on
      this: ``SELECT count(*) FROM event_data;`` on the Odoo database.
    * **Everything it carried now has a better home.** The counts and durations
      are a vendor-computed summary of excursions this module detects itself
      and stores one row per excursion (``AlarmEvent``, with the limits
      snapshotted onto it); battery arrives as ``Metric.battery_voltage`` on
      the reading stream rather than as a string on a summary.
    * **It does not fit ``AlarmEvent``, and should not be made to.** That model
      means *one excursion*: it requires a ``metric``, a ``trigger_value`` and
      a ``peak_value``, none of which a deployment summary carries, and every
      legacy field was stored as ``Char`` — dates and counts included. Forcing
      summary rows into it would corrupt the one thing the table is for. If
      these rows are ever wanted here, they need their own table, not a third
      ``AlarmKind``.

``_cron_run_code_at_6am_and_6pm`` — photoperiod monitoring
    Fetched light intensity at 06:00 and 18:00 and notified if the lights were
    still on in the morning window or still off in the evening one. Also dead:
    its ``light_data_cron`` is commented out in
    ``data/fetch_hobolink_data.xml``, and both helpers it called
    (``get_light_intensity``, ``get_date_range``) are commented out in
    ``models/utils.py``. So not porting it is no regression — but ``Threshold``
    is a static min/max band with no time-of-day dimension, so a light cycle
    cannot currently be *configured* either, and light cycle is a controlled
    macroenvironment parameter under the *Guide for the Care and Use of
    Laboratory Animals*. That is an open capability gap, not a closed decision:
    see ``docs/ENVIRONMENTAL_PHOTOPERIOD_DESIGN.md``.
"""
