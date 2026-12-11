"""Product image storage + renditions + D-11 fallback/write-redirect (PROD-106b)."""

import io
import os
import uuid

import pytest
from fastapi import HTTPException, UploadFile
from PIL import Image

from api.v1.products.images import (
    redirect_write_target,
    resolve_image_for,
    store_product_image,
)


@pytest.fixture
def local_storage(tmp_path, monkeypatch):
    import core.storage as storage

    monkeypatch.setattr(storage, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "_r2_configured", lambda: False)
    return tmp_path


def _png_upload(color=(255, 0, 0), size=(2000, 1500)) -> UploadFile:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    buf.seek(0)
    return UploadFile(file=buf, filename="product.png")


def test_store_generates_four_renditions(db, seeded_company, local_storage):
    row = store_product_image(
        db,
        company_id=seeded_company.id,
        owner_type="template",
        owner_id=uuid.uuid4(),
        upload=_png_upload(),
    )
    assert row.key_1024 and row.key_512 and row.key_256 and row.key_128
    for key in (row.storage_key, row.key_1024, row.key_512, row.key_256, row.key_128):
        assert os.path.exists(os.path.join(str(local_storage), key)), key


def test_resolve_falls_back_to_template(db, seeded_company, local_storage):
    template_id = uuid.uuid4()
    variant_id = uuid.uuid4()
    store_product_image(
        db,
        company_id=seeded_company.id,
        owner_type="template",
        owner_id=template_id,
        upload=_png_upload(),
    )
    # Variant has no image of its own → resolves to the template's.
    resolved = resolve_image_for(
        db,
        company_id=seeded_company.id,
        owner_type="variant",
        owner_id=variant_id,
        template_owner_id=template_id,
    )
    assert resolved is not None
    assert resolved.owner_type == "template"
    assert resolved.owner_id == template_id


def test_write_redirects_to_template_when_single_variant():
    template_id = uuid.uuid4()
    variant_id = uuid.uuid4()
    # ≤1 active variant → variant image write redirects to the template.
    assert redirect_write_target(
        "variant", variant_id, active_variant_count=1, template_owner_id=template_id
    ) == ("template", template_id)
    # Multiple active variants → write stays on the variant.
    assert redirect_write_target(
        "variant", variant_id, active_variant_count=3, template_owner_id=template_id
    ) == ("variant", variant_id)


def test_non_image_upload_rejected(db, seeded_company, local_storage):
    bad = UploadFile(file=io.BytesIO(b"not an image"), filename="notes.txt")
    with pytest.raises(HTTPException) as exc:
        store_product_image(
            db,
            company_id=seeded_company.id,
            owner_type="template",
            owner_id=uuid.uuid4(),
            upload=bad,
        )
    assert exc.value.status_code == 422
