"""Barcodes and substance numbers — pure formatting, no I/O.

Two legacy defects this replaces:

* **Barcodes were not 12 digits.** ``generate_barcode()`` did
  ``random.sample(range(12), 12)`` — sampling the *integers* 0 to 11, so two of
  the twelve "digits" were the two-character tokens ``10`` and ``11``. The
  joined string could be 14 characters, and the label template branches on
  ``len(barcode) == 13`` / ``== 8`` to pick a symbology, so those substances
  printed as Code128 when EAN-13 was intended.
* **Barcodes were not unique.** The constraint meant to enforce it was spelled
  ``_sql_contraints`` — not Odoo's ``_sql_constraints`` — in all four models, so
  it was silently never created, and nothing checked before assigning.

Here a barcode is a real EAN-13: twelve digits plus a check digit, so a scanner
that misreads a digit gets nothing back instead of a plausible wrong substance.
The uniqueness guarantee is a database constraint plus a bounded retry, in
``services/substances.py``.

One documented limit: EAN-13 weights alternate 1 and 3, so swapping two adjacent
digits shifts the weighted sum by twice their difference — invisible modulo 10
when that difference is exactly 5. A validating barcode is very probably the
right one, not certainly, and a custody record should never rest on the scan
alone.

Substance numbers keep the legacy shape — a per-kind prefix, the year, and a
counter — but both the counter and the ``PREFIX-YY-`` formatting are the
sequences module's own (``services/substances.py::_next_number`` passes the
prefix through as ``next_by_code``'s own ``prefix`` override, with a
``%(y)s`` token standing in for the year). The legacy daily counters compared
a ``Date`` column against ``datetime.now()``, a comparison that never
matches, so the count was almost always zero and numbers collided.
"""

from __future__ import annotations

import secrets

from .custody import SubstanceKind
from .errors import DomainError

#: Prefix per register. Controlled substances substitute the three-letter code
#: of the substance's name instead, preserving the legacy convention that a DEA
#: log entry is readable as "which drug" at a glance.
KIND_PREFIXES: dict[SubstanceKind, str] = {
    SubstanceKind.test_article: "",
    SubstanceKind.reagent: "R",
    SubstanceKind.controlled: "CS",
    SubstanceKind.veterinary: "V",
}

EAN13_LENGTH = 13


def ean13_check_digit(body: str) -> str:
    """The thirteenth digit of an EAN-13, from the first twelve.

    Weights alternate 1 and 3 from the left; the check digit is whatever brings
    the weighted sum up to a multiple of ten.
    """
    if len(body) != EAN13_LENGTH - 1 or not body.isdigit():
        raise DomainError(
            "barcode.invalid_body",
            f"an EAN-13 body must be exactly {EAN13_LENGTH - 1} digits",
            status_hint=422,
        )
    total = sum(
        int(digit) * (3 if index % 2 else 1) for index, digit in enumerate(body)
    )
    return str((10 - total % 10) % 10)


def is_valid_ean13(value: str) -> bool:
    if len(value) != EAN13_LENGTH or not value.isdigit():
        return False
    return ean13_check_digit(value[:-1]) == value[-1]


def generate_barcode(*, rng: secrets.SystemRandom | None = None) -> str:
    """A random, well-formed EAN-13.

    Random rather than sequential so a barcode carries no information: printing
    a label that encodes "the 47th controlled substance we received" would put
    inventory counts on a box that leaves the building.

    Uses ``secrets`` rather than ``random`` — not because these are secret, but
    because the module-level ``random`` is seeded per process, and two workers
    starting together would otherwise issue the same first barcode.
    """
    source = rng or secrets.SystemRandom()
    body = "".join(str(source.randrange(10)) for _ in range(EAN13_LENGTH - 1))
    return body + ean13_check_digit(body)


def controlled_substance_prefix(name_code: str | None) -> str:
    """The first three letters of a controlled substance's drug name, for its
    number's ``PREFIX-YY-NNNN`` -- e.g. ``ketamine`` gives ``KET``.

    A DEA log reads better with the drug in the number, and the legacy
    system did the same. Used only for ``SubstanceKind.controlled``; every
    other kind uses its fixed ``KIND_PREFIXES`` entry instead.
    """
    if not name_code:
        raise DomainError(
            "substance_number.name_code_required",
            "a controlled substance number needs the substance name's code",
            status_hint=422,
        )
    prefix = "".join(c for c in name_code if c.isalnum())[:3].upper()
    if not prefix:
        raise DomainError(
            "substance_number.name_code_unusable",
            f"{name_code!r} yields no usable prefix",
            status_hint=422,
        )
    return prefix
