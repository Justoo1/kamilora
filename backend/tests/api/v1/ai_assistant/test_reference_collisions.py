"""CI guard: no two modules may claim the same reference-number prefix or
alias — the overlap that sent a Deviation Tracker question to search_qadm.

``test_no_module_claims_another_modules_prefix_or_alias`` is EXPECTED TO FAIL
until the DEV- / NCR- / CAPA- overlap between qadm and deviation_tracker is
resolved by the owning teams: both modules seed those prefixes from separate
counters (sequences/seed.py qadm_* vs dvt_*), so the same number can exist in
both. It is deliberately not baselined away.
"""

from api.v1.ai_assistant.references import (
    SEQUENCE_CODE_OWNERS,
    Claim,
    all_claims,
    collisions,
    render_collisions,
    stable_prefix,
)


def test_no_module_claims_another_modules_prefix_or_alias():
    found = collisions(all_claims())
    assert not found, (
        "Two modules claim the same reference prefix or alias — the assistant "
        "cannot route these unambiguously:\n" + render_collisions(found)
    )


def test_collision_check_detects_a_duplicated_prefix():
    claims = [
        Claim("reference_prefix", "ABC-", "alpha", "sequences code 'a'"),
        Claim("reference_prefix", "ABC-", "beta", "AI_HINTS"),
        Claim("reference_prefix", "XYZ-", "alpha", "sequences code 'x'"),
        Claim("alias", "widgets", "alpha", "AI_APP_ALIASES"),
        Claim("alias", "widgets", "alpha", "AI_HINTS"),  # same module: fine
    ]
    found = collisions(claims)
    assert list(found) == [("reference_prefix", "ABC-")]
    assert {c.module for c in found[("reference_prefix", "ABC-")]} == {"alpha", "beta"}


def test_every_sequence_code_has_an_owner():
    from api.v1.sequences.seed import SEQUENCE_DEFAULTS

    missing = sorted(set(SEQUENCE_DEFAULTS) - set(SEQUENCE_CODE_OWNERS))
    assert not missing, (
        f"sequence code(s) {missing} have no owner in "
        "ai_assistant/references.py SEQUENCE_CODE_OWNERS"
    )


def test_stable_prefix():
    assert stable_prefix("DEV-%(range_year)s-") == "DEV-"
    assert stable_prefix("BILL/%(range_year)s/") == "BILL/"
    assert stable_prefix("%(range_year)s%(doy)s-") == ""
    assert stable_prefix("") == ""
