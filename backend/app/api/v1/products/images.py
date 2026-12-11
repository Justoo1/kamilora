"""Product image storage + renditions (D-11).

Stores an uploaded image via ``core.storage`` and generates the four Odoo
``image.mixin`` renditions (1024/512/256/128) on upload with Pillow. Implements
the variant→template fallback and the "write to the template instead" inverse
rule against the (owner_type, owner_id) abstraction (D-11) — so it stays
decoupled from the catalog tables.
"""

import io
import uuid

from fastapi import HTTPException, UploadFile, status
from PIL import Image, UnidentifiedImageError
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.storage import store_bytes

from .models import ProductImage

_RENDITIONS = (1024, 512, 256, 128)
_FORMAT_EXT = {"JPEG": ("jpg", "image/jpeg"), "PNG": ("png", "image/png")}


def _open_image(data: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
        return img
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Uploaded file is not a valid image.",
        ) from exc


def _encode(img: Image.Image, fmt: str) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def store_product_image(
    db: Session,
    *,
    company_id,
    owner_type: str,
    owner_id,
    upload: UploadFile,
) -> ProductImage:
    """Store the original + four renditions and persist a ``ProductImage`` row."""
    data = upload.file.read()
    img = _open_image(data)
    fmt = (img.format or "PNG").upper()
    if fmt not in _FORMAT_EXT:
        fmt = "PNG"
    ext, mime = _FORMAT_EXT[fmt]

    subdir = f"products/{company_id}"
    backend, original_key = store_bytes(
        data, subdir=subdir, filename=f"{uuid.uuid4()}.{ext}", mime_type=mime
    )

    keys: dict[int, str] = {}
    for size in _RENDITIONS:
        rendition = img.copy()
        rendition.thumbnail((size, size))
        _, key = store_bytes(
            _encode(rendition, fmt),
            subdir=subdir,
            filename=f"{uuid.uuid4()}.{ext}",
            mime_type=mime,
        )
        keys[size] = key

    row = ProductImage(
        company_id=company_id,
        owner_type=owner_type,
        owner_id=owner_id,
        storage_backend=backend,
        storage_key=original_key,
        key_1024=keys[1024],
        key_512=keys[512],
        key_256=keys[256],
        key_128=keys[128],
        mime_type=mime,
        size_bytes=len(data),
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return row


def resolve_image_for(
    db: Session,
    *,
    company_id,
    owner_type: str,
    owner_id,
    template_owner_id=None,
) -> ProductImage | None:
    """Return the owner's image, falling back to the template's when a variant
    has none (§4.3 / product.py:158-176 fallback rule)."""
    own = (
        db.query(ProductImage)
        .filter_by(company_id=company_id, owner_type=owner_type, owner_id=owner_id)
        .order_by(ProductImage.is_main.desc(), ProductImage.sequence)
        .first()
    )
    if own is not None:
        return own
    if owner_type == "variant" and template_owner_id is not None:
        return (
            db.query(ProductImage)
            .filter_by(
                company_id=company_id, owner_type="template", owner_id=template_owner_id
            )
            .order_by(ProductImage.is_main.desc(), ProductImage.sequence)
            .first()
        )
    return None


def redirect_write_target(
    owner_type: str,
    owner_id,
    *,
    active_variant_count: int,
    template_owner_id=None,
) -> tuple[str, object]:
    """Inverse rule (D-11): writing a variant image when the template has ≤1
    active variant redirects the write to the template."""
    if (
        owner_type == "variant"
        and active_variant_count <= 1
        and template_owner_id is not None
    ):
        return ("template", template_owner_id)
    return (owner_type, owner_id)
