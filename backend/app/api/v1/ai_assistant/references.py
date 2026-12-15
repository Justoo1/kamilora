"""Reference-number prefixes and aliases: which module claims what.

The assistant routes a quoted reference ("DEV-2026-0027") or a keyword
("deviations") to a module. Two modules claiming the same prefix or alias is
exactly how a Deviation Tracker question ended up in ``search_qadm``, so every
claim is collected here and the CI guard (tests/api/v1/ai_assistant/
test_reference_collisions.py) fails when two modules claim the same one.

Sources of claims:
- the sequences module's seeded codes (``SEQUENCE_DEFAULTS``) — the stable
  part of each prefix before any ``%(...)s`` token, owned by the module whose
  records it numbers (``SEQUENCE_CODE_OWNERS``; every code must be listed);
- Tier 1 hints: ``reference_prefix`` / ``aliases`` in a module's ``AI_HINTS``
  or a route's ``x-ai``;
- Tier 2: ``AI_APP_ALIASES`` exported by a module's ``ai_tools.py``.

Nothing here decides who is right when two modules collide — that is a
product decision; this module only makes the collision impossible to miss.
"""

from collections import defaultdict
from dataclasses import dataclass

# Sequence code → the module whose records the number identifies.
SEQUENCE_CODE_OWNERS: dict[str, str] = {
    "po": "purchase",
    "so": "sales",
    "bill": "accounting",
    "rinv": "accounting",
    "rbill": "accounting",
    "pay": "accounting",
    "stm": "accounting",
    "misc": "accounting",
    # Inventory valuation journal entries: drawn by inventory/valuation_posting
    # but the numbered record is an accounting journal entry.
    "stj": "accounting",
    "invoice": "accounting",
    "sr_study": "study_radar",
    "st_test_article": "substance_tracker",
    "st_reagent": "substance_tracker",
    "st_controlled_substance": "substance_tracker",
    "st_veterinary_medicine": "substance_tracker",
    "tsys": "test_management",
    # Cost Estimate numbers (EST/00042).
    "est": "pt_costing",
    "item_request": "supply_ordering",
    "qadm_audit": "qadm",
    "qadm_report_production": "qadm",
    "qadm_capa": "qadm",
    "qadm_deviation": "qadm",
    "qadm_ncr": "qadm",
    "dvt_deviation": "deviation_tracker",
    "dvt_ncr": "deviation_tracker",
    "dvt_capa": "deviation_tracker",
    "vet_case": "veterinary",
    "sch_student": "school",
    "fee_receipt": "fees",
    "adm_application": "admissions",
}


@dataclass(frozen=True)
class Claim:
    kind: str  # "reference_prefix" | "alias"
    value: str  # normalized
    module: str
    source: str  # where the claim comes from — the evidence in a report


def stable_prefix(prefix: str) -> str:
    """'DEV-%(range_year)s-' → 'DEV-'; a prefix that starts with a token
    (invoice numbers) or is empty claims nothing."""
    return prefix.split("%(", 1)[0].strip().upper()


def sequence_claims() -> list[Claim]:
    from api.v1.sequences.seed import SEQUENCE_DEFAULTS

    claims = []
    for code, (prefix, _suffix, _padding, _date_range) in SEQUENCE_DEFAULTS.items():
        stable = stable_prefix(prefix)
        if not stable:
            continue
        owner = SEQUENCE_CODE_OWNERS.get(code)
        if owner is None:
            continue  # test_every_sequence_code_has_an_owner catches this
        claims.append(
            Claim(
                "reference_prefix",
                stable,
                owner,
                f"sequences code '{code}' ({prefix!r})",
            )
        )
    return claims


def hint_claims() -> list[Claim]:
    from .tools.catalog import get_catalog

    claims = []
    for module in get_catalog().modules.values():
        for prefix in module.reference_prefixes:
            claims.append(
                Claim(
                    "reference_prefix",
                    prefix.strip().upper(),
                    module.module,
                    "AI_HINTS",
                )
            )
        for alias in module.aliases:
            claims.append(Claim("alias", _alias(alias), module.module, "AI_HINTS"))
        for entity in module.entities.values():
            where = f"hint on {entity.entity}"
            for prefix in entity.reference_prefixes:
                claims.append(
                    Claim(
                        "reference_prefix", prefix.strip().upper(), module.module, where
                    )
                )
            for alias in entity.aliases:
                claims.append(Claim("alias", _alias(alias), module.module, where))
    return claims


def tier2_claims() -> list[Claim]:
    from .tools.discovery import APP_META, ensure_discovered

    ensure_discovered()
    return [
        Claim("alias", _alias(alias), app, "AI_APP_ALIASES")
        for app, meta in APP_META.items()
        for alias in meta.aliases
    ]


def _alias(value: str) -> str:
    return " ".join(value.lower().split())


def all_claims() -> list[Claim]:
    return sequence_claims() + hint_claims() + tier2_claims()


def collisions(claims: list[Claim]) -> dict[tuple[str, str], list[Claim]]:
    """(kind, value) → the claims, for every value claimed by 2+ modules."""
    grouped: dict[tuple[str, str], list[Claim]] = defaultdict(list)
    for claim in claims:
        grouped[(claim.kind, claim.value)].append(claim)
    return {
        key: sorted(group, key=lambda c: (c.module, c.source))
        for key, group in sorted(grouped.items())
        if len({c.module for c in group}) > 1
    }


def prefix_map(claims: list[Claim]) -> dict[str, list[str]]:
    out: dict[str, set[str]] = defaultdict(set)
    for claim in claims:
        if claim.kind == "reference_prefix":
            out[claim.value].add(claim.module)
    return {prefix: sorted(mods) for prefix, mods in sorted(out.items())}


def render_collisions(found: dict[tuple[str, str], list[Claim]]) -> str:
    lines = []
    for (kind, value), group in found.items():
        lines.append(f"{kind} {value!r}:")
        lines += [f"  - {c.module}  ← {c.source}" for c in group]
    return "\n".join(lines)
