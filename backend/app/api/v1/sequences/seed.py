"""Seed the code-addressed document-number sequences, one set per company.

The ten codes below are what every numbering call site draws from, via
``next_by_code(db, company_id, "<code>")``. They were originally created by
migration ``3b4c5d6e7f8a``, which backfilled one row per existing company — and
then returned early when there were none:

    if not companies:
        # No companies yet; nothing to backfill
        return

So a database migrated before its first company was created got no sequences at
all, and nothing provisioned them afterwards. Every document then failed to
number with "No sequence configured for ...", which is what this seeder fixes.

Deliberately per-company rather than one shared global row. ``next_by_code``
does fall back to a sequence with ``company_id IS NULL``, and seeding globals
would be less code — but these are ``no_gap`` sequences, whose draw locks the
counter row, so a single global row would hand out one interleaved run of
numbers across every tenant (PO00001 to one company, PO00002 to the next). A
tenant's document numbers are its own.

Shapes mirror the migration's INSERT, with one documented correction: the
migration dropped the "/" separator and the year token from every code that
used the old `{prefix}{separator}{YEAR}{separator}{SEQ}` formula, turning
`BILL/2026/0001` into `BILL0001`. `bill`, `rinv` and `rbill` are restored here
because tests pin that format.

KNOWN GAP: `pay`, `stm` and `misc` were built by the same old formula and so
carry the same regression, but no test pins their format, so they are left as
the migration created them rather than changed unverified. Decide those
deliberately before relying on their shape.
"""

from sqlalchemy.orm import Session

# code -> (prefix, suffix, padding, restart_number)
#
# `restart_number` gives a code its own counter per restart period (day,
# month or calendar year), via SequenceDateRange rows drawn under the same
# row lock -- see `SequenceRestartPeriod` in models.py. Only Study Radar's
# study number needs it today: its format carries a two-digit year, so a
# counter that ran on across the year boundary would make the year token
# meaningless. The value here is always the plain string matching one of
# that enum's members ("false"/"daily"/"monthly"/"yearly") rather than the
# enum itself, so this module-level dict doesn't need to import models.py
# (the deferred import below is for `Sequence`/`SequenceImplementation`
# only) -- SQLAlchemy's Enum column coerces a matching string on assignment.
#
# Mostly the migration's shapes, with one correction. The migration's own
# defaults table carried a `separator` ("/") and the old per-model numbering
# built `{prefix}{separator}{YEAR}{separator}{SEQ}` — but its INSERT used only
# prefix/suffix/padding, so the separator and the year were silently dropped and
# bills started numbering `BILL0001` instead of `BILL/2026/0001`. The three
# codes with a test pinning that format are restored below; see the module
# docstring for the ones that are not.
SEQUENCE_DEFAULTS: dict[str, tuple[str, str, int, str]] = {
    "po": ("PO", "", 5, "false"),
    "so": ("SO", "", 5, "false"),
    "bill": ("BILL/%(range_year)s/", "", 4, "false"),
    "rinv": ("RINV/%(range_year)s/", "", 5, "false"),
    "rbill": ("RBILL/%(range_year)s/", "", 5, "false"),
    "pay": ("PAY", "", 5, "false"),
    "stm": ("STM", "", 5, "false"),
    "misc": ("MISC", "", 5, "false"),
    # Inventory valuation entries, numbered like the other accounting documents
    # that carry the year (BILL, RINV, RBILL): the year in the prefix, one
    # running counter.
    "stj": ("STJ/%(range_year)s/", "", 5, "false"),
    # Invoice numbers carry the year and day-of-year rather than a word prefix.
    "invoice": ("%(range_year)s%(doy)s-", "", 3, "false"),
    # Study Radar study numbers (spec 5.2). The counter is the NNN in
    # `SCYY-NNNS`; study_radar composes the surrounding digits itself, so this
    # sequence carries no prefix or suffix of its own. Year-scoped, because the
    # format's own YY token only means anything if the counter resets with it --
    # and because the legacy rollover, which reset the counter by hand and
    # returned the literal "001", is what produced duplicate study numbers.
    "sr_study": ("", "", 3, "yearly"),
    # Substance Tracker: one counter per register, restarting each day
    # (`R261205-01`, `R261205-02`, then `R261206-01`). Separate because a gap
    # in the reagent numbers appearing in the controlled-substance log is
    # exactly the kind of thing a DEA inspection asks about. That module
    # passes the register prefix (R, V, the drug's code) as an override; the
    # date sits in the suffix, which the engine places before the counter.
    "st_test_article": ("", "%(y)s%(month)s%(day)s-", 2, "daily"),
    "st_reagent": ("", "%(y)s%(month)s%(day)s-", 2, "daily"),
    "st_controlled_substance": ("", "%(y)s%(month)s%(day)s-", 2, "daily"),
    "st_veterinary_medicine": ("", "%(y)s%(month)s%(day)s-", 2, "daily"),
    # Test system (animal) ID numbers. Padded to 5 like the document codes
    # above rather than carrying a year: a colony animal outlives the year it
    # arrived in, and the number is read off a cage card.
    "tsys": ("TS", "", 5, "false"),
    # Cost Estimate numbers (EST/00042). A running counter, never resetting —
    # unlike chem_inventory's per-day number, this format carries no date
    # token, so the plain never-restart path here is enough on its own.
    "est": ("EST/", "", 5, "false"),
    # Supply ordering item request numbers (IR00001). Padded like the
    # document codes, no year: a request is quoted in a chat and on a PO line
    # months after it was raised, and a restart each January would make two
    # requests share a number.
    "item_request": ("IR", "", 5, "false"),
    # QADM audit numbers (AUD-2026-0001). Year-scoped, no_gap: an audit
    # trail's own numbering gap is exactly the kind of thing a GLP inspection
    # asks about.
    "qadm_audit": ("AUD-%(range_year)s-", "", 4, "yearly"),
    # QADM report production numbers (RPT-2026-0001). Same reasoning as
    # qadm_audit.
    "qadm_report_production": ("RPT-%(range_year)s-", "", 4, "yearly"),
    # QADM CAPA numbers (QCAPA-2026-0001). Same reasoning as qadm_audit.
    # QADM's CAPA / deviation / NCR series carry a Q so they never share a
    # prefix with the Deviation Tracker's own CAPA-/DEV-/NCR- series below —
    # two independent counters behind one prefix produce two records with the
    # same number (see migration d5f2a9c4b81e).
    "qadm_capa": ("QCAPA-%(range_year)s-", "", 4, "yearly"),
    # QADM deviation numbers (QDEV-2026-0001). Independent series from NCRs
    # below — a run of NCRs must not leave gaps in the deviation series.
    "qadm_deviation": ("QDEV-%(range_year)s-", "", 4, "yearly"),
    # QADM non-conformance numbers (QNCR-2026-0001). Same reasoning.
    "qadm_ncr": ("QNCR-%(range_year)s-", "", 4, "yearly"),
    # Deviation Tracker deviation numbers (DEV-2026-0001). Independent series
    # from NCRs below — a run of NCRs must not leave gaps in the deviation
    # series. Standalone module, own codes — not shared with qadm_deviation.
    "dvt_deviation": ("DEV-%(range_year)s-", "", 4, "yearly"),
    # Deviation Tracker non-conformance numbers (NCR-2026-0001). Same reasoning.
    "dvt_ncr": ("NCR-%(range_year)s-", "", 4, "yearly"),
    # Deviation Tracker CAPA numbers (CAPA-2026-0001). Same reasoning as
    # dvt_deviation.
    "dvt_capa": ("CAPA-%(range_year)s-", "", 4, "yearly"),
    # Veterinary Care case numbers. `VET00001` — the Odoo addon's own
    # `ir.sequence` (prefix VET, padding 5, no year), kept so imported tasks
    # keep the numbers people already quote.
    "vet_case": ("VET", "", 5, "false"),
    # School student numbers (STU00001). No year: a student keeps one number
    # from admission to graduation, and it is printed on report cards and
    # fee receipts for years. A school with its own numbering types it.
    "sch_student": ("STU", "", 5, "false"),
    # Fees receipt numbers (RCT/2026/00001). The year in the prefix and a
    # counter that restarts with it, like a cash book a school starts afresh
    # each January.
    "fee_receipt": ("RCT/%(range_year)s/", "", 5, "yearly"),
    # Admission application references (ADM/2026/00001): what a family quotes
    # when they ring the school, so it carries the year they applied in.
    "adm_application": ("ADM/%(range_year)s/", "", 5, "yearly"),
}


def seed_sequences_for_company(db: Session, company_id) -> int:
    """Give one company any of the ten sequences it is missing.

    Idempotent: existing codes are left exactly as they are, so a tenant that
    has customised a prefix or advanced a counter keeps both. Returns how many
    rows were created. Does not commit — the caller owns the transaction.
    """
    from .models import Sequence, SequenceImplementation

    existing = {
        code
        for (code,) in db.query(Sequence.code).filter(
            Sequence.company_id == company_id,
            Sequence.code.isnot(None),
        )
    }

    created = 0
    for code, (prefix, suffix, padding, restart_number) in SEQUENCE_DEFAULTS.items():
        if code in existing:
            continue
        db.add(
            Sequence(
                name=f"{code.upper()} Sequence",
                code=code,
                implementation=SequenceImplementation.no_gap,
                active=True,
                prefix=prefix,
                suffix=suffix,
                number_next=1,
                number_increment=1,
                padding=padding,
                company_id=company_id,
                restart_number=restart_number,
            )
        )
        created += 1
    return created


def seed_sequence_defaults(db: Session) -> None:
    """Entry point — top up every company's sequences. Safe to run repeatedly."""
    from api.v1.company.models import Company

    for company in db.query(Company).all():
        seed_sequences_for_company(db, company.id)
    db.commit()
