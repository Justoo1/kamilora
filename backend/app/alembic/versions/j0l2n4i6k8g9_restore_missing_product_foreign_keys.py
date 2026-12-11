"""restore the four products foreign keys a repair migration dropped

Revision ID: j0l2n4i6k8g9
Revises: i9k1m3h5j7f8
Create Date: 2026-09-29

`d3c6b8522f00` (repair products schema drift) drops four foreign keys and then
recreates each one only if an inspector snapshot says it is missing. The
snapshot is taken before the drops, so it still lists all four, the recreate is
skipped, and the keys are simply gone. That is every database the migration has
run on: dev, CI, and any region deployed since. The tests never noticed because
they build their schema with `create_all`, straight from the models, which have
had the keys all along.

What went unguarded:

* ``uoms.category_id`` → ``uom_categories`` (CASCADE) — deleting a unit
  category left its units behind, pointing at nothing.
* ``product_templates.uom_po_id`` → ``uoms`` (RESTRICT) — a unit could be
  deleted while a product was still bought in it.
* ``product_categories.parent_id`` → ``product_categories`` (CASCADE)
* ``product_template_attr_line_values.value_id`` → ``product_attribute_values``
  (RESTRICT)

The last two are also refused in the service layer, so for those this restores
a second guard rather than closing an open hole.

A key cannot be added over rows that break it, so those are repaired first,
each in the way that loses the least:

* A unit whose category is gone gets its category back — re-created under the
  same id as "Restored units …". Deleting the unit instead could fail, or take
  data with it, wherever a product or document still uses it; this way every
  reference survives and the units' ratios still mean what they meant.
* A product whose purchase unit is gone buys in its stocking unit, which is
  what "same as the stocking unit" means.
* A category whose parent is gone moves under its company's default root (or
  becomes a root where there is none), and its full name and its descendants'
  are rebuilt to match.
* A product's link to an attribute value that no longer exists is removed:
  there is nothing to point it back at.

Each key is added only if the table does not already have it, so a database
that kept them is left as it is. `repair` and `restore_keys` take a plain
connection so the repair can be tested without Alembic (see
``tests/api/v1/products/test_restore_foreign_keys.py``).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "j0l2n4i6k8g9"
down_revision: str | Sequence[str] | None = "i9k1m3h5j7f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# (constraint, table, column, referred table, on delete) — named as Postgres
# names them for a key declared on the model, so a fresh `create_all` database
# and a migrated one end up identical.
FOREIGN_KEYS = [
    ("uoms_category_id_fkey", "uoms", "category_id", "uom_categories", "CASCADE"),
    (
        "product_templates_uom_po_id_fkey",
        "product_templates",
        "uom_po_id",
        "uoms",
        "RESTRICT",
    ),
    (
        "product_categories_parent_id_fkey",
        "product_categories",
        "parent_id",
        "product_categories",
        "CASCADE",
    ),
    (
        "product_template_attr_line_values_value_id_fkey",
        "product_template_attr_line_values",
        "value_id",
        "product_attribute_values",
        "RESTRICT",
    ),
]


_RESTORE_UNIT_CATEGORIES = """
INSERT INTO uom_categories (id, company_id, name, active, is_seed, created_at, updated_at)
SELECT u.category_id,
       (array_agg(u.company_id))[1],
       'Restored units ' || left(u.category_id::text, 8),
       true,
       false,
       now(),
       now()
FROM uoms u
WHERE NOT EXISTS (SELECT 1 FROM uom_categories c WHERE c.id = u.category_id)
GROUP BY u.category_id
"""

_RESET_PURCHASE_UNITS = """
UPDATE product_templates t
SET uom_po_id = t.uom_id
WHERE NOT EXISTS (SELECT 1 FROM uoms u WHERE u.id = t.uom_po_id)
"""

_REPARENT_CATEGORIES = """
UPDATE product_categories c
SET parent_id = (
    SELECT r.id
    FROM product_categories r
    WHERE r.company_id = c.company_id
      AND r.is_seed
      AND r.parent_id IS NULL
      AND r.id <> c.id
    ORDER BY r.created_at, r.id
    LIMIT 1
)
WHERE c.parent_id IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM product_categories p WHERE p.id = c.parent_id)
RETURNING c.id
"""

# Rebuilt from the moved categories down, in the "Parent / Child" form the
# service writes (`recompute_complete_name`).
_RENAME_MOVED_SUBTREES = """
WITH RECURSIVE tree AS (
    SELECT c.id,
           CASE WHEN p.id IS NULL THEN c.name
                ELSE COALESCE(p.complete_name, p.name) || ' / ' || c.name
           END AS path
    FROM product_categories c
    LEFT JOIN product_categories p ON p.id = c.parent_id
    WHERE c.id = ANY(:moved)
  UNION ALL
    SELECT c.id, tree.path || ' / ' || c.name
    FROM product_categories c
    JOIN tree ON c.parent_id = tree.id
)
UPDATE product_categories x
SET complete_name = tree.path
FROM tree
WHERE x.id = tree.id
"""

_DROP_DANGLING_VALUE_LINKS = """
DELETE FROM product_template_attr_line_values l
WHERE NOT EXISTS (SELECT 1 FROM product_attribute_values v WHERE v.id = l.value_id)
"""


def repair(conn) -> dict[str, int]:
    """Fix the rows that would stop the keys going on. Returns what it changed."""
    restored = conn.execute(sa.text(_RESTORE_UNIT_CATEGORIES)).rowcount
    reset = conn.execute(sa.text(_RESET_PURCHASE_UNITS)).rowcount
    moved = [row[0] for row in conn.execute(sa.text(_REPARENT_CATEGORIES))]
    if moved:
        conn.execute(sa.text(_RENAME_MOVED_SUBTREES), {"moved": moved})
    dropped = conn.execute(sa.text(_DROP_DANGLING_VALUE_LINKS)).rowcount
    return {
        "unit_categories_restored": restored,
        "purchase_units_reset": reset,
        "categories_reparented": len(moved),
        "value_links_removed": dropped,
    }


def restore_keys(conn) -> list[str]:
    """Add each key the table does not already have. Returns the ones added."""
    added = []
    for name, table, column, referred, ondelete in FOREIGN_KEYS:
        # A fresh inspector each time: it caches, and the previous iteration
        # may have just changed what is there.
        existing = sa.inspect(conn).get_foreign_keys(table)
        if any(
            fk["referred_table"] == referred and fk["constrained_columns"] == [column]
            for fk in existing
        ):
            continue
        conn.execute(
            sa.text(
                f'ALTER TABLE "{table}" ADD CONSTRAINT "{name}" '
                f'FOREIGN KEY ("{column}") REFERENCES "{referred}" (id) '
                f"ON DELETE {ondelete}"
            )
        )
        added.append(name)
    return added


def upgrade() -> None:
    bind = op.get_bind()
    repair(bind)
    restore_keys(bind)


def downgrade() -> None:
    # The keys only. The repaired rows stay repaired: putting them back broken
    # would serve nobody.
    for name, table, *_ in FOREIGN_KEYS:
        op.execute(f'ALTER TABLE "{table}" DROP CONSTRAINT IF EXISTS "{name}"')
