"""PROD-221 (backend gap-fill): image upload/display routes over the
foundations PROD-106 service (D-11) — upload with renditions, variant→
template fallback, and the ≤1-active-variant write-redirect inverse rule.
"""

import io
import uuid

from PIL import Image

from api.v1.products.models import ProductImage, ProductVariant, UoM, UoMCategory


def _png_bytes(size=(64, 64)):
    img = Image.new("RGB", size, color=(120, 40, 200))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


def _ensure_uom(db, company_id):
    uom = db.query(UoM).filter_by(company_id=company_id).first()
    if uom is None:
        cat = UoMCategory(company_id=company_id, name=f"U {uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        uom = UoM(company_id=company_id, category_id=cat.id, name="Units")
        db.add(uom)
        db.commit()
    return uom


def _post_template(client, db, headers, company_id):
    uom = _ensure_uom(db, company_id)
    tr = client.post(
        "/products",
        json={"name": f"Tmpl {uuid.uuid4().hex[:6]}", "uom_id": str(uom.id)},
        headers=headers,
    )
    assert tr.status_code == 201, tr.text
    return tr.json()


def _upload(client, headers, path):
    return client.post(
        path,
        files={"file": ("photo.png", _png_bytes(), "image/png")},
        headers=headers,
    )


def test_template_image_upload_and_list(
    client, db, seeded_company, product_admin_headers
):
    template = _post_template(client, db, product_admin_headers, seeded_company.id)

    resp = _upload(client, product_admin_headers, f"/products/{template['id']}/images")
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["owner_type"] == "template"
    assert body["url"]
    assert body["url_128"]  # renditions generated

    listed = client.get(
        f"/products/{template['id']}/images", headers=product_admin_headers
    ).json()
    assert [row["id"] for row in listed] == [body["id"]]


def test_variant_image_write_redirects_to_template_when_single_variant(
    client, db, seeded_company, product_admin_headers
):
    # D-11 inverse rule: ≤1 active variant ⇒ the write lands on the TEMPLATE.
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    variant = db.query(ProductVariant).filter_by(product_tmpl_id=template["id"]).one()

    resp = _upload(
        client, product_admin_headers, f"/products/variants/{variant.id}/images"
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["owner_type"] == "template"
    assert resp.json()["owner_id"] == template["id"]


def test_variant_image_resolves_with_template_fallback(
    client, db, seeded_company, product_admin_headers
):
    template = _post_template(client, db, product_admin_headers, seeded_company.id)
    variant = db.query(ProductVariant).filter_by(product_tmpl_id=template["id"]).one()
    assert (
        client.get(
            f"/products/variants/{variant.id}/image", headers=product_admin_headers
        ).json()
        is None
    )

    _upload(client, product_admin_headers, f"/products/{template['id']}/images")

    resolved = client.get(
        f"/products/variants/{variant.id}/image", headers=product_admin_headers
    ).json()
    assert resolved is not None
    assert resolved["owner_type"] == "template"  # fallback reached the template

    rows = (
        db.query(ProductImage)
        .filter_by(company_id=seeded_company.id, owner_id=template["id"])
        .count()
    )
    assert rows == 1
