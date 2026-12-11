"""PROD-207a — §5.2 combination possibility, pruning iteration, and
closest-combination completion.

This module is the CANONICAL owner of combination possibility (the PROD-206a
inline stub delegates here — no parallel copy survives):

- **Config-level possible** (product_template.py:833-874): exactly one PTAV
  per relevant line; PTAVs belong to those lines; all active; no PTAV
  excluded by another in the same combination. Same-template exclusions are
  SYMMETRIC — the check walks every PTAV of the combination, which applies
  the rule in both directions (756-770 inverse-completion equivalent).
- **Fully possible** (876-927): dynamic template → the matching variant must
  not exist archived; non-dynamic → a matching ACTIVE variant must exist
  (lookup orders ``active DESC`` so an archived duplicate never shadows the
  active row); no PTAV excluded by the ``parent_combination``
  (cross-template exclusions are DIRECTIONAL, 790-813).
- **Variant lookup** (929-943, 1004-1020): strip no_variant PTAVs, match on
  ``combination_indices`` — a D-4 indexed lookup, NO ormcache.
- **Iteration** (``_get_possible_combinations`` + ``_cartesian_product``,
  1042-1171): yields in attribute-sequence then value-sequence order via an
  early-pruning cartesian generator (the §14 performance contract: first
  combination of 10 attributes × 50 values with exclusions < 0.5 s).
  Archived templates yield nothing.
- **Closest combination** (1186-1217): complete the given combination; on
  failure progressively drop the LAST value and retry.
"""

from collections import defaultdict

from sqlalchemy.orm import Session, object_session

from .models import (
    CreateVariantMode,
    ProductTemplate,
    ProductTemplateAttributeExclusion,
    ProductTemplateAttributeLine,
    ProductTemplateAttributeValue,
    ProductVariant,
)

# ── Line/PTAV ordering helpers (shared with the §5.1 engine) ──────────────────


def active_lines(template: ProductTemplate) -> list[ProductTemplateAttributeLine]:
    return sorted(
        (line for line in template.attribute_lines if line.active),
        key=lambda line: (line.sequence, str(line.id)),
    )


def valid_lines(template: ProductTemplate) -> list[ProductTemplateAttributeLine]:
    """A line participates in generation/configuration iff active with ≥1
    value (product_template.py:688-699)."""
    return [line for line in active_lines(template) if line.values]


def without_no_variant_lines(
    lines: list[ProductTemplateAttributeLine],
) -> list[ProductTemplateAttributeLine]:
    return [
        line
        for line in lines
        if line.attribute.create_variant != CreateVariantMode.no_variant
    ]


def active_ptavs(
    line: ProductTemplateAttributeLine,
) -> list[ProductTemplateAttributeValue]:
    """Active PTAVs of a line in value-sequence order (§5.2 iteration order)."""
    return sorted(
        (p for p in line.product_template_value_ids if p.ptav_active),
        key=lambda p: (
            p.product_attribute_value.sequence if p.product_attribute_value else 0,
            str(p.product_attribute_value_id),
        ),
    )


def strip_no_variant_ptavs(ptavs) -> list[ProductTemplateAttributeValue]:
    return [
        p
        for p in ptavs
        if p.attribute is None
        or p.attribute.create_variant != CreateVariantMode.no_variant
    ]


def has_dynamic_attributes(template: ProductTemplate) -> bool:
    """product_template.py:684-693 — any dynamic attribute on a VALID line."""
    return any(
        line.attribute.create_variant == CreateVariantMode.dynamic
        for line in valid_lines(template)
    )


def ids2str(ptavs) -> str:
    """The D-4 combination key: comma-joined sorted PTAV ids
    (product_attribute.py ``_ids2str``)."""
    return ",".join(sorted(str(p.id) for p in ptavs))


# ── Exclusion maps (§4.8) ─────────────────────────────────────────────────────


def get_own_exclusions(template: ProductTemplate) -> dict:
    """ptav id → excluded ptav ids, same-template exclusions only
    (product_template.py:772-788). Not inverse-completed: every consumer
    walks every PTAV of a combination, which yields the symmetric effect.

    Batched in ONE query — per-PTAV lazy ``exclude_for`` loads are an N+1
    that blows the §14 iteration budget on large templates."""
    exclusions: dict = {
        ptav.id: set()
        for line in valid_lines(template)
        for ptav in line.product_template_value_ids
    }
    db = object_session(template)
    if db is None or not exclusions:
        return exclusions
    rows = (
        db.query(ProductTemplateAttributeExclusion)
        .filter(
            ProductTemplateAttributeExclusion.product_tmpl_id == template.id,
            ProductTemplateAttributeExclusion.product_template_attribute_value_id.in_(
                exclusions
            ),
        )
        .all()
    )
    for exclusion in rows:
        owner_id = exclusion.product_template_attribute_value_id
        exclusions[owner_id] |= {v.id for v in exclusion.value_ids}
    return exclusions


def get_parent_excluded_ids(template: ProductTemplate, parent_combination) -> set:
    """PTAV ids on THIS template excluded by the parent combination —
    directional (product_template.py:790-813). An exclusion row with an
    EMPTY value set excludes the whole template under that parent value
    (806-811)."""
    if not parent_combination:
        return set()
    excluded: set = set()
    for parent_ptav in parent_combination:
        for exclusion in parent_ptav.exclude_for:
            if exclusion.product_tmpl_id != template.id:
                continue
            if exclusion.value_ids:
                excluded |= {v.id for v in exclusion.value_ids}
            else:
                excluded |= {
                    p.id
                    for line in valid_lines(template)
                    for p in line.product_template_value_ids
                }
    return excluded


# ── Possibility checks (§5.2) ─────────────────────────────────────────────────


def is_combination_possible_by_config(
    template: ProductTemplate, combination, ignore_no_variant: bool = False
) -> bool:
    """product_template.py:833-874."""
    lines = valid_lines(template)
    if ignore_no_variant:
        lines = without_no_variant_lines(lines)
    combination = list(combination)
    if len(combination) != len(lines):
        return False
    if {p.attribute_line_id for p in combination} != {line.id for line in lines}:
        return False
    active_ptav_ids = {p.id for line in lines for p in active_ptavs(line)}
    if any(p.id not in active_ptav_ids for p in combination):
        return False
    exclusions = get_own_exclusions(template)
    combination_ids = {p.id for p in combination}
    for ptav in combination:
        if exclusions.get(ptav.id) and exclusions[ptav.id] & combination_ids:
            return False
    return True


def get_variant_for_combination(
    db: Session, template: ProductTemplate, combination
) -> ProductVariant | None:
    """product_template.py:929-943, 1004-1020 — strip no_variant PTAVs, match
    on combination_indices (D-4 indexed lookup, no cache), prefer active.
    Over/under-defined combinations match nothing (exact key)."""
    key = ids2str(strip_no_variant_ptavs(combination))
    query = db.query(ProductVariant).filter_by(product_tmpl_id=template.id)
    if key:
        query = query.filter(ProductVariant.combination_indices == key)
    else:
        query = query.filter(
            (ProductVariant.combination_indices == "")
            | (ProductVariant.combination_indices.is_(None))
        )
    return query.order_by(ProductVariant.active.desc()).first()


def is_combination_possible(
    db: Session,
    template: ProductTemplate,
    combination,
    parent_combination=None,
    ignore_no_variant: bool = False,
) -> bool:
    """The canonical fully-possible check (product_template.py:876-927)."""
    combination = list(combination)
    if not is_combination_possible_by_config(template, combination, ignore_no_variant):
        return False

    variant = get_variant_for_combination(db, template, combination)
    if has_dynamic_attributes(template):
        if variant is not None and not variant.active:
            # Dynamic and the variant has been archived deliberately.
            return False
    else:
        if variant is None or not variant.active:
            # Not dynamic: the variant has been archived or deleted.
            return False

    if parent_combination:
        excluded = get_parent_excluded_ids(template, parent_combination)
        if excluded & {p.id for p in combination}:
            return False
    return True


# ── Early-pruning iteration (product_template.py:1042-1171) ───────────────────


def _pruning_cartesian(template, values_per_line, parent_combination):
    """Faithful port of ``_cartesian_product``: equivalent to
    itertools.product but skips invalid PARTIAL combinations before they are
    complete — with 'A' excluding 'C', the whole 'A'×'C'×range(1e6) subtree
    is skipped instead of filtered after the fact."""
    if not values_per_line:
        return

    own = get_own_exclusions(template)
    all_exclusions = {
        ptav.id: own.get(ptav.id, set())
        for line_values in values_per_line
        for ptav in line_values
    }
    # >0 means the value is currently rejected; several values can reject the
    # same value, hence a counter incremented/decremented as the partial
    # combination grows/shrinks.
    current_exclusions: dict = defaultdict(int)
    for excluded_id in get_parent_excluded_ids(template, parent_combination):
        current_exclusions[excluded_id] += 1

    partial: list = []
    partial_ids: set = set()
    # Per line: index of the selected value; -1 = nothing picked yet.
    value_index_per_line = [-1] * len(values_per_line)
    line_index = 0

    while True:
        line_values = values_per_line[line_index]
        current_index = value_index_per_line[line_index]

        # Remove the current line's value (last appended) from the partial
        # combination before moving to its next value.
        if current_index >= 0:
            leaving = line_values[current_index]
            for excluded_id in all_exclusions[leaving.id]:
                current_exclusions[excluded_id] -= 1
            partial.pop()
            partial_ids.discard(leaving.id)

        if current_index < len(line_values) - 1:
            value_index_per_line[line_index] += 1
            current = line_values[value_index_per_line[line_index]]
        elif line_index != 0:
            # Line exhausted: reset it and backtrack to the previous line.
            value_index_per_line[line_index] = -1
            line_index -= 1
            continue
        else:
            break  # first line exhausted — done

        for excluded_id in all_exclusions[current.id]:
            current_exclusions[excluded_id] += 1
        partial.append(current)
        partial_ids.add(current.id)

        # Prune: an included value rejects the current one, or the current
        # one rejects an included value (symmetry).
        if current_exclusions[current.id] or any(
            excluded_id in partial_ids for excluded_id in all_exclusions[current.id]
        ):
            continue

        if line_index == len(values_per_line) - 1:
            yield list(partial)
        else:
            line_index += 1


def iter_possible_combinations(
    db: Session,
    template: ProductTemplate,
    parent_combination=None,
    necessary_values=None,
):
    """``_get_possible_combinations`` (1102-1171): possible combinations in
    attribute-sequence then value-sequence order. Archived template yields
    nothing. ``necessary_values`` must be in every yielded combination."""
    if not template.active:
        return

    necessary = list(necessary_values or [])
    necessary_line_ids = {p.attribute_line_id for p in necessary}
    lines = [
        line for line in valid_lines(template) if line.id not in necessary_line_ids
    ]

    if not lines and is_combination_possible(
        db, template, necessary, parent_combination
    ):
        yield list(necessary)

    values_per_line = [active_ptavs(line) for line in lines]
    for partial in _pruning_cartesian(template, values_per_line, parent_combination):
        combination = partial + necessary
        if is_combination_possible(db, template, combination, parent_combination):
            yield combination


def get_closest_combination(
    db: Session, template: ProductTemplate, combination
) -> list[ProductTemplateAttributeValue]:
    """``_get_closest_possible_combination(s)`` (1186-1217): complete the
    given combination; while impossible, progressively drop the LAST value
    and retry. Empty result means no combination is possible at all (or the
    empty combination itself, for templates without attribute lines)."""
    combination = list(combination)
    while True:
        first = next(
            iter_possible_combinations(db, template, necessary_values=combination),
            None,
        )
        if first is not None:
            return first
        if not combination:
            return []
        combination = combination[:-1]
