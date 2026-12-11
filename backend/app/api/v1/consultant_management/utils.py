import base64
import binascii

from fastapi import HTTPException, status

# Accepted e-signature payloads: a canvas-captured PNG/JPEG as a base64 data URL.
# Mirrors api/v1/hr/utils.py::validate_signature_data_url — kept local rather than
# imported so this module has no dependency on the hr package.
_ALLOWED_SIGNATURE_PREFIXES = (
    "data:image/png;base64,",
    "data:image/jpeg;base64,",
)
_MAX_SIGNATURE_BYTES = 256 * 1024  # 256 KB decoded


def validate_signature_data_url(value: str) -> None:
    """Reject anything that is not a small base64 PNG/JPEG data URL."""
    if not isinstance(value, str) or not value.startswith(_ALLOWED_SIGNATURE_PREFIXES):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Signature must be a base64-encoded PNG or JPEG data URL",
        )
    b64 = value.split(",", 1)[1] if "," in value else ""
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Signature payload is not valid base64",
        ) from exc
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Signature payload is empty",
        )
    if len(raw) > _MAX_SIGNATURE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Signature image exceeds the maximum allowed size",
        )
