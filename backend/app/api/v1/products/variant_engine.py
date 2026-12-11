"""PROD-206a — the §5.1 central variant-generation pipeline.

Every write path converges on ``regenerate_variants(db, template)``
(product_template.py:589-668): template create, attribute-line mutation,
PTAV sync, exclusion writes, template re-activation. Steps:

0. Sync PTAVs from each line's value_ids (§4.7,
   product_attribute.py:307-370).
1. ``no_variant`` lines are excluded from generation entirely.
2. Single-value lines write their PTAV onto existing variants in place.
3. Non-dynamic templates iterate the cartesian product of active PTAVs
   (attribute-sequence then value-sequence order); each combination
   reactivates an archived variant with the same PTAV set or creates one.
4. Any dynamic attribute ⇒ create NOTHING up-front; only reactivate
   existing variants whose combination is still possible.
5. Unmatched variants are delete-or-archived (D-5 — explicit referential
   check instead of Odoo's savepoint dichotomy).
6. >1000 variants to generate ⇒ error telling the user to switch the
   Create Variants mode (640-644).
7. Deleting obsolete variants that would cascade into deleting the
   template ⇒ "no possible variant" error (666-668).

Combination possibility is owned by the canonical §5.2 module
(``combinations.py``, PROD-207a) — the engine delegates to it; the PROD-206a
inline stub is gone (no parallel copy survives).
"""

import itertools
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.delete_guard import referenced_ids as _referenced_ids

from .combinations import (
    active_lines as _active_lines,
)
from .combinations import (
    active_ptavs as _active_ptavs,
)
from .combinations import (
    get_variant_for_combination,
    has_dynamic_attributes,
    is_combination_possible,
    is_combination_possible_by_config,
)
from .combinations import (
    ids2str as _ids2str,
)
from .combinations import (
    strip_no_variant_ptavs as _strip_no_variant_ptavs,
)
from .combinations import (
    valid_lines as _valid_lines,
)
from .combinations import (
    without_no_variant_lines as _without_no_variant_lines,
)
from .models import (
    CreateVariantMode,
    ProductTemplate,
    ProductTemplateAttributeLine,
    ProductTemplateAttributeValue,
    ProductVariant,
    product_variant_combination,
)

# product_template.py:640-644.
VARIANT_CAP_MESSAGE = (
    "The number of variants to generate is too high. "
    "You should either not generate variants for each combination or generate "
    "them on demand from the sales order. To do so, open the form view of "
    "attributes and change the mode of *Create Variants*."
)

# product_template.py:666-668.
NO_POSSIBLE_VARIANT_MESSAGE = (
    "This configuration of product attributes, values, and exclusions would "
    "lead to no possible variant. Please archive or delete your product "
    "directly if intended."
)


def _validation_error(detail: str):
    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail)


def _write_combination(variant: ProductVariant, ptavs) -> None:
    """Write the PTAV set from the variant side (product_attribute.py:443-455)
    keeping ``combination_indices`` in lockstep (its Odoo compute)."""
    ptavs = list(ptavs)
    variant.product_template_attribute_values = ptavs
    variant.combination_indices = _ids2str(ptavs)


# ── D-5: explicit referential check (replaces the savepoint dichotomy) ────────
#
# ``_referenced_ids`` is ``core/delete_guard.py::referenced_ids`` — promoted out
# of this module once the 2026-10 cross-module delete audit needed the same
# "is this row still referenced?" check everywhere, not just here.


def delete_or_archive_variants(
    db: Session, variants
) -> tuple[list[ProductVariant], list[ProductVariant]]:
    """D-5 ``_unlink_or_archive`` (product.py:381-418): delete unreferenced
    variants, archive the rest. Returns (deleted, archived)."""
    variants = list(variants)
    if not variants:
        return [], []
    referenced = _referenced_ids(db, "product_variants", {v.id for v in variants})
    deleted, archived = [], []
    for variant in variants:
        if variant.id in referenced:
            variant.active = False
            archived.append(variant)
        else:
            db.delete(variant)
            deleted.append(variant)
    db.flush()
    return deleted, archived


def _variants_of_ptavs(db: Session, ptavs) -> dict:
    """id → variant for every variant carrying any of the given PTAVs."""
    ptav_ids = [p.id for p in ptavs]
    if not ptav_ids:
        return {}
    variants = (
        db.query(ProductVariant)
        .join(
            product_variant_combination,
            product_variant_combination.c.product_product_id == ProductVariant.id,
        )
        .filter(
            product_variant_combination.c.product_template_attribute_value_id.in_(
                ptav_ids
            )
        )
        .all()
    )
    return {v.id: v for v in variants}


def unlink_or_archive_ptavs(db: Session, ptavs) -> None:
    """§4.7 PTAV unlink (product_attribute.py:475-505): single-value-line
    PTAVs are detached from their variants in place first; the PTAVs'
    remaining variants are delete-or-archived; then each PTAV is deleted
    when unreferenced, archived otherwise (D-5)."""
    ptavs = list(ptavs)
    if not ptavs:
        return
    for ptav in ptavs:
        line = ptav.attribute_line
        # Single-value lines count archived PTAVs too (475-489).
        if line is not None and len(line.product_template_value_ids) == 1:
            for variant in _variants_of_ptavs(db, [ptav]).values():
                _write_combination(
                    variant,
                    [
                        p
                        for p in variant.product_template_attribute_values
                        if p.id != ptav.id
                    ],
                )
    db.flush()
    # Remove potentially blocking references (490-495).
    delete_or_archive_variants(db, _variants_of_ptavs(db, ptavs).values())
    referenced = _referenced_ids(
        db, "product_template_attribute_values", {p.id for p in ptavs}
    )
    for ptav in ptavs:
        if ptav.id in referenced:
            ptav.ptav_active = False
        else:
            db.delete(ptav)
    db.flush()


# ── Step 0: PTAV sync (§4.7) ──────────────────────────────────────────────────


def _collect_line_ptav_changes(
    db: Session, line: ProductTemplateAttributeLine
) -> list[ProductTemplateAttributeValue]:
    """One line of ``_update_product_template_attribute_values``
    (product_attribute.py:307-370). Reactivates/creates PTAVs for the line's
    value_ids and returns the unlink candidates (marked inactive so following
    lines can steal them — the final unlink happens template-wide)."""
    to_unlink: list[ProductTemplateAttributeValue] = []
    remaining = {value.id: value for value in line.values}
    for ptav in line.product_template_value_ids:
        if ptav.product_attribute_value_id not in remaining:
            # Values that existed but don't anymore — ignore those already
            # archived (they could not be deleted previously).
            if ptav.ptav_active:
                ptav.ptav_active = False
                to_unlink.append(ptav)
        else:
            remaining.pop(ptav.product_attribute_value_id)
            if not ptav.ptav_active:
                ptav.ptav_active = True
    for value_id in remaining:
        # The line's own PTAVs were handled above; if the line was deleted
        # and recreated for the same attribute, expand the search to any
        # archived PTAV with matching template+attribute+value (337-355).
        archived = (
            db.query(ProductTemplateAttributeValue)
            .filter_by(
                ptav_active=False,
                product_tmpl_id=line.product_tmpl_id,
                attribute_id=line.attribute_id,
                product_attribute_value_id=value_id,
            )
            .first()
        )
        if archived is not None:
            archived.ptav_active = True
            # Move through the relationship so both lines' loaded collections
            # stay coherent within the transaction.
            line.product_template_value_ids.append(archived)
            if archived in to_unlink:
                to_unlink.remove(archived)
        else:
            line.product_template_value_ids.append(
                ProductTemplateAttributeValue(
                    company_id=line.company_id,
                    product_attribute_value_id=value_id,
                    product_tmpl_id=line.product_tmpl_id,
                    attribute_id=line.attribute_id,
                )
            )
    db.flush()
    return to_unlink


def sync_template_ptavs(db: Session, template: ProductTemplate) -> None:
    """Step 0 for every active line of the template."""
    to_unlink: list[ProductTemplateAttributeValue] = []
    for line in _active_lines(template):
        to_unlink.extend(_collect_line_ptav_changes(db, line))
    # A later line may have stolen (reactivated) a candidate.
    unlink_or_archive_ptavs(db, [p for p in to_unlink if not p.ptav_active])


# ── Steps 1-7: variant generation (product_template.py:589-668) ───────────────


def _ordered_existing_variants(db: Session, template) -> list[ProductVariant]:
    """All variants (incl. archived) ordered so that a dict keyed on the
    combination prefers ACTIVE variants, oldest first — Odoo's
    ``sorted(lambda p: (p.active, -p.id))`` + last-write-wins."""
    variants = db.query(ProductVariant).filter_by(product_tmpl_id=template.id).all()

    def newest_first(v):
        return (
            v.created_at.isoformat() if v.created_at else "",
            str(v.id),
        )

    inactive = sorted(
        (v for v in variants if not v.active), key=newest_first, reverse=True
    )
    active = sorted((v for v in variants if v.active), key=newest_first, reverse=True)
    return inactive + active


def _generate_variants(db: Session, template: ProductTemplate) -> None:
    lines_without_no_variant = _without_no_variant_lines(_valid_lines(template))
    all_variants = _ordered_existing_variants(db, template)

    # Step 2 — single-value lines don't recreate variants: write the PTAV
    # onto every existing variant whose resulting combination stays valid
    # (596-608).
    single_value_ptavs = [
        _active_ptavs(line)[0]
        for line in lines_without_no_variant
        if len(_active_ptavs(line)) == 1
    ]
    if single_value_ptavs:
        expected_line_ids = {line.id for line in lines_without_no_variant}
        for variant in all_variants:
            combination = {p.id: p for p in variant.product_template_attribute_values}
            for ptav in single_value_ptavs:
                combination.setdefault(ptav.id, ptav)
            covered_lines = [p.attribute_line_id for p in combination.values()]
            if (
                len(combination) == len(lines_without_no_variant)
                and set(covered_lines) == expected_line_ids
                and len(covered_lines) == len(set(covered_lines))
            ):
                _write_combination(variant, combination.values())
        db.flush()

    existing: dict[str, ProductVariant] = {
        (v.combination_indices or ""): v for v in all_variants
    }

    variants_to_activate: list[ProductVariant] = []
    combinations_to_create: list[list[ProductTemplateAttributeValue]] = []

    if not has_dynamic_attributes(template):
        # Step 3 — cartesian product in attribute-sequence then
        # value-sequence order; no lines ⇒ one empty combination (618-619).
        for combination_tuple in itertools.product(
            *[_active_ptavs(line) for line in lines_without_no_variant]
        ):
            combination = list(combination_tuple)
            if not is_combination_possible_by_config(
                template, combination, ignore_no_variant=True
            ):
                continue
            key = _ids2str(combination)
            if key in existing:
                variants_to_activate.append(existing[key])
            else:
                combinations_to_create.append(combination)
                if len(combinations_to_create) > 1000:
                    _validation_error(VARIANT_CAP_MESSAGE)  # step 6
    else:
        # Step 4 — dynamic: create NOTHING up-front, only reactivate
        # variants whose combination is still possible (648-656).
        for variant in existing.values():
            if is_combination_possible_by_config(
                template,
                variant.product_template_attribute_values,
                ignore_no_variant=True,
            ):
                variants_to_activate.append(variant)

    activate_ids = {v.id for v in variants_to_activate}
    for variant in variants_to_activate:
        variant.active = True
    for combination in combinations_to_create:
        variant = ProductVariant(
            company_id=template.company_id,
            product_tmpl_id=template.id,
            active=template.active,
        )
        _write_combination(variant, combination)
        db.add(variant)
    db.flush()

    # Step 5 — everything unmatched is delete-or-archived (D-5).
    unmatched = [v for v in all_variants if v.id not in activate_ids]
    deleted, _archived = delete_or_archive_variants(db, unmatched)

    # Step 7 — in Odoo, deleting the last variant of a non-dynamic template
    # cascades into deleting the template itself (product.py:353-374); the
    # regeneration guard turns that into an explicit error (666-668).
    if deleted and not has_dynamic_attributes(template):
        remaining = (
            db.query(ProductVariant).filter_by(product_tmpl_id=template.id).count()
        )
        if remaining == 0:
            _validation_error(NO_POSSIBLE_VARIANT_MESSAGE)


def _recompute_has_configurable_attributes(template: ProductTemplate) -> None:
    """§4.2 stored compute (product_template.py:157-164): any dynamic
    attribute OR any line with ≥2 values."""
    active_lines = _active_lines(template)
    template.has_configurable_attributes = any(
        line.attribute.create_variant == CreateVariantMode.dynamic
        for line in active_lines
    ) or any(len(line.values) > 1 for line in active_lines)


def regenerate_variants(db: Session, template: ProductTemplate) -> None:
    """The §5.1 pipeline. Runs inside the caller's transaction — nothing is
    committed here, so cap/guard errors roll the whole mutation back."""
    db.flush()
    sync_template_ptavs(db, template)  # step 0
    _generate_variants(db, template)  # steps 1-7
    _recompute_has_configurable_attributes(template)
    db.flush()


# ── PTAL unlink (§4.6 — used by line removal, full lifecycle in PROD-206b) ────


def unlink_attribute_lines(db: Session, lines, regenerate: bool = True) -> None:
    """product_attribute.py:273-305: unlink the lines' active PTAVs first
    (removes blocking references), then delete each line whose remaining
    PTAVs are unreferenced and archive the rest (clearing value_ids, §4.6),
    then regenerate the affected templates. ``regenerate=False`` lets the
    declarative PUT (PROD-206b) batch several mutations under ONE final
    regeneration."""
    lines = list(lines)
    if not lines:
        return
    templates = {line.product_tmpl_id: line.template for line in lines}
    active_ptavs = [
        ptav
        for line in lines
        for ptav in line.product_template_value_ids
        if ptav.ptav_active
    ]
    unlink_or_archive_ptavs(db, active_ptavs)
    for line in lines:
        remaining = {p.id for p in line.product_template_value_ids}
        if _referenced_ids(db, "product_template_attribute_values", remaining):
            # Deleting the line would cascade into referenced PTAVs — archive
            # it instead, clearing value_ids (product_attribute.py:259-262).
            line.active = False
            line.values = []
        else:
            # Remove through the relationship (delete-orphan) so the
            # template's loaded collection stays coherent for the
            # regeneration that follows in this transaction.
            if line.template is not None:
                line.template.attribute_lines.remove(line)
            else:
                db.delete(line)
    db.flush()
    if regenerate:
        for template in templates.values():
            regenerate_variants(db, template)


# ── On-demand creation (product_template.py:945-990) ──────────────────────────


def create_variant_on_demand(
    db: Session, template: ProductTemplate, ptav_ids: list[UUID]
) -> ProductVariant | None:
    """Return the variant matching the combination, creating it only when the
    template has dynamic attributes AND the combination is possible. The
    combination must include no_variant PTAVs (needed for the possibility
    check) — they are stripped from the created variant. A deliberately
    archived variant is returned as-is, NOT reactivated (the possibility
    check sees it archived — 968-971)."""
    combination = (
        db.query(ProductTemplateAttributeValue)
        .filter(
            ProductTemplateAttributeValue.id.in_(ptav_ids),
            ProductTemplateAttributeValue.product_tmpl_id == template.id,
        )
        .all()
    )
    variant = get_variant_for_combination(db, template, combination)
    if variant is not None:
        if (
            not variant.active
            and has_dynamic_attributes(template)
            and is_combination_possible(db, template, combination)
        ):
            variant.active = True
        return variant

    if not has_dynamic_attributes(template):
        return None
    if not is_combination_possible(db, template, combination):
        return None

    variant = ProductVariant(
        company_id=template.company_id, product_tmpl_id=template.id, active=True
    )
    _write_combination(variant, _strip_no_variant_ptavs(combination))
    db.add(variant)
    db.flush()
    return variant
