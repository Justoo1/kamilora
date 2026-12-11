"""The four products foreign keys `j0l2n4i6k8g9` restores, and its repair.

A repair migration (`d3c6b8522f00`) dropped these keys and never put them
back, so every migrated database has been running without them. The test
database is built with `create_all`, from the models, and so has them — which
is how the gap went unnoticed. Each test here drops them inside a transaction,
plants the rows a migrated database could hold, runs the migration's own
`repair` and `restore_keys`, and rolls the whole thing back.
"""

import importlib.util
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from api.v1.products.models import (
    ProductAttribute,
    ProductCategory,
    ProductTemplate,
    ProductTemplateAttributeLine,
    UoM,
    UoMCategory,
    product_template_attr_line_values,
)

MIGRATION = (
    Path(__file__).resolve().parents[4]
    / "app"
    / "alembic"
    / "versions"
    / "j0l2n4i6k8g9_restore_missing_product_foreign_keys.py"
)


def _migration():
    spec = importlib.util.spec_from_file_location("restore_product_fks", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def migrated(app, db, seeded_company):
    """A connection, mid-transaction, with the four keys gone."""
    from core.db import engine

    # The shared session may be idle in a transaction holding read locks on
    # these tables; ALTER TABLE would wait on it forever.
    db.rollback()
    mig = _migration()
    conn = engine.connect()
    trans = conn.begin()
    conn.execute(sa.text("SET LOCAL lock_timeout = '15s'"))
    for name, table, *_ in mig.FOREIGN_KEYS:
        conn.execute(sa.text(f'ALTER TABLE "{table}" DROP CONSTRAINT "{name}"'))
    try:
        yield mig, conn
    finally:
        trans.rollback()
        conn.close()


def _keys(conn):
    names = set()
    inspector = sa.inspect(conn)
    for table in (
        "uoms",
        "product_templates",
        "product_categories",
        "product_template_attr_line_values",
    ):
        names |= {fk["name"] for fk in inspector.get_foreign_keys(table)}
    return names


def test_the_four_keys_go_back_on_and_only_once(migrated):
    mig, conn = migrated
    wanted = {name for name, *_ in mig.FOREIGN_KEYS}
    assert not wanted & _keys(conn)

    assert set(mig.restore_keys(conn)) == wanted
    assert wanted <= _keys(conn)
    # A database that already has them is left alone.
    assert mig.restore_keys(conn) == []


def test_rows_that_break_the_keys_are_repaired_without_losing_anything(
    migrated, seeded_company
):
    mig, conn = migrated
    cid = seeded_company.id
    token = uuid.uuid4().hex[:6]
    gone = uuid.uuid4  # an id nothing has

    session = Session(bind=conn)
    root = (
        session.query(ProductCategory)
        .filter_by(company_id=cid, is_seed=True, parent_id=None)
        .first()
    )
    if root is None:
        root = ProductCategory(
            company_id=cid, name="Default", complete_name="Default", is_seed=True
        )
        session.add(root)
    units = UoMCategory(company_id=cid, name=f"Kept {token}")
    session.add(units)
    session.flush()
    each = UoM(
        company_id=cid, category_id=units.id, name=f"each {token}", uom_type="reference"
    )

    lost_category = gone()
    lost_unit = UoM(
        company_id=cid,
        category_id=lost_category,
        name=f"lost {token}",
        uom_type="reference",
    )
    session.add_all([each, lost_unit])
    session.flush()

    # Counted in a unit that exists, bought in one that does not.
    product = ProductTemplate(
        company_id=cid,
        name=f"Product {token}",
        uom_id=each.id,
        uom_po_id=gone(),
        categ_id=root.id,
    )
    stray = ProductCategory(
        company_id=cid,
        name=f"Stray {token}",
        parent_id=gone(),
        complete_name=f"Gone / Stray {token}",
    )
    session.add_all([product, stray])
    session.flush()
    leaf = ProductCategory(
        company_id=cid,
        name=f"Leaf {token}",
        parent_id=stray.id,
        complete_name=f"Gone / Stray {token} / Leaf {token}",
    )
    attribute = ProductAttribute(company_id=cid, name=f"Size {token}")
    session.add_all([leaf, attribute])
    session.flush()
    line = ProductTemplateAttributeLine(
        company_id=cid, product_tmpl_id=product.id, attribute_id=attribute.id
    )
    session.add(line)
    session.flush()
    conn.execute(
        product_template_attr_line_values.insert().values(
            line_id=line.id, value_id=gone()
        )
    )

    changed = mig.repair(conn)

    assert changed == {
        "unit_categories_restored": 1,
        "purchase_units_reset": 1,
        "categories_reparented": 1,
        "value_links_removed": 1,
    }
    # The unit keeps its category, re-created under the id it pointed at.
    restored = conn.execute(
        sa.text("SELECT name, company_id FROM uom_categories WHERE id = :id"),
        {"id": lost_category},
    ).one()
    assert restored.name == f"Restored units {str(lost_category)[:8]}"
    assert restored.company_id == cid
    # Bought in what it is counted in.
    assert (
        conn.execute(
            sa.text("SELECT uom_po_id FROM product_templates WHERE id = :id"),
            {"id": product.id},
        ).scalar()
        == each.id
    )
    # Under the default root, with its name and its child's rebuilt.
    base = root.complete_name or root.name
    rows = dict(
        conn.execute(
            sa.text(
                "SELECT id, complete_name FROM product_categories WHERE id IN (:a, :b)"
            ),
            {"a": stray.id, "b": leaf.id},
        ).all()
    )
    assert (
        conn.execute(
            sa.text("SELECT parent_id FROM product_categories WHERE id = :id"),
            {"id": stray.id},
        ).scalar()
        == root.id
    )
    assert rows[stray.id] == f"{base} / Stray {token}"
    assert rows[leaf.id] == f"{base} / Stray {token} / Leaf {token}"
    # The link to a value that does not exist is gone.
    assert (
        conn.execute(
            sa.text(
                "SELECT count(*) FROM product_template_attr_line_values WHERE line_id = :id"
            ),
            {"id": line.id},
        ).scalar()
        == 0
    )

    # And with nothing left in the way, every key goes on.
    assert len(mig.restore_keys(conn)) == 4
