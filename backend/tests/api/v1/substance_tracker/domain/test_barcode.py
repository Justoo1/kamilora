"""Barcodes and substance numbers.

The legacy generator was ``random.sample(range(12), 12)`` — sampling the
integers 0 to 11, so two of the twelve "digits" were the two-character tokens
``10`` and ``11``. The joined string could be fourteen characters, and the label
template picked its symbology from the string's length.
"""

import pytest

from api.v1.substance_tracker.domain.barcode import (
    EAN13_LENGTH,
    controlled_substance_prefix,
    ean13_check_digit,
    generate_barcode,
    is_valid_ean13,
)
from api.v1.substance_tracker.domain.errors import DomainError

# ── Barcodes ──────────────────────────────────────────────────────────────────


def test_a_generated_barcode_is_thirteen_digits():
    """The property the legacy generator did not have: every character is a
    digit, and there are exactly thirteen of them."""
    barcode = generate_barcode()
    assert len(barcode) == EAN13_LENGTH
    assert barcode.isdigit()


def test_a_generated_barcode_carries_a_valid_check_digit():
    """So a scanner can reject a misread instead of returning a plausible
    wrong substance."""
    assert is_valid_ean13(generate_barcode())


def test_generated_barcodes_differ():
    """Seeded `random` would hand two workers starting together the same first
    barcode; `secrets.SystemRandom` does not."""
    assert len({generate_barcode() for _ in range(200)}) > 190


def test_the_check_digit_matches_a_known_ean13():
    # 4006381333931 is the EAN-13 in the GS1 specification's own example.
    assert ean13_check_digit("400638133393") == "1"


@pytest.mark.parametrize("pair", ["12", "34", "07", "89"])
def test_a_transposed_digit_fails_validation(pair):
    """The point of a check digit: a transposition resolves to nothing rather
    than to a different substance.

    The pairs here all differ by something other than 5 — see the test below for
    why that matters. Picking "the first adjacent digits that differ" would make
    this flaky, which is exactly how it first failed.
    """
    body = pair + "0" * 10
    barcode = body + ean13_check_digit(body)
    transposed = pair[::-1] + "0" * 10 + barcode[-1]
    assert not is_valid_ean13(transposed)


@pytest.mark.parametrize("pair", ["05", "16", "27", "38", "49"])
def test_ean13_cannot_catch_a_transposition_of_digits_differing_by_five(pair):
    """A known, documented blind spot in EAN-13 — not a defect here.

    The weights alternate 1 and 3, so swapping adjacent digits a and b shifts
    the weighted sum by 2|a-b|, which is invisible modulo 10 exactly when
    |a-b| == 5. Pinned so nobody later "discovers" it and assumes the check
    digit is broken, and so the limit on what a scan alone proves is on record:
    a barcode that validates is very probably right, not certainly right.
    """
    body = pair + "0" * 10
    check = ean13_check_digit(body)
    transposed = pair[::-1] + "0" * 10
    assert ean13_check_digit(transposed) == check
    assert is_valid_ean13(transposed + check)


@pytest.mark.parametrize(
    "bad",
    ["", "12345", "abcdefghijklm", "400638133393", "40063813339311"],
)
def test_malformed_barcodes_are_invalid(bad):
    assert not is_valid_ean13(bad)


def test_a_legacy_style_barcode_is_recognised_as_invalid():
    """Migrated substances will carry these. A label that will not scan should
    be identifiable before it is stuck to a jar, not after."""
    # What `random.sample(range(12), 12)` could produce: fourteen characters.
    assert not is_valid_ean13("10110123456789")


def test_an_undersized_body_is_rejected():
    with pytest.raises(DomainError) as exc:
        ean13_check_digit("123")
    assert exc.value.code == "barcode.invalid_body"


# ── Controlled substance prefix ────────────────────────────────────────────
#
# The rest of a substance's number -- the year and the zero-padded counter --
# is the sequences module's own now (``services/substances.py::_next_number``
# passes this prefix straight through as ``next_by_code``'s ``prefix``
# override); nothing here formats a full number any more.


def test_a_controlled_substance_prefix_is_the_drugs_own_name():
    """The legacy convention, kept: a DEA log entry reads as "which drug" at a
    glance."""
    assert controlled_substance_prefix("ketamine") == "KET"


def test_a_controlled_substance_number_needs_the_drug_name():
    with pytest.raises(DomainError) as exc:
        controlled_substance_prefix(None)
    assert exc.value.code == "substance_number.name_code_required"


def test_a_name_code_with_no_letters_is_rejected():
    with pytest.raises(DomainError) as exc:
        controlled_substance_prefix("---")
    assert exc.value.code == "substance_number.name_code_unusable"
