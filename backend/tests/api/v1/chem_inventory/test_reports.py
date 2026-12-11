"""The chemical register printed to PDF (`GET /chem_inventory/reports/chemical-list`)."""

from __future__ import annotations

import base64
import binascii
import re
import zlib

from .test_chemicals import _create


def _pdf_text(content: bytes) -> bytes:
    """reportlab's `SimpleDocTemplate` compresses its content streams (often
    ASCII85 on top of FlateDecode), so a chemical's number does not appear as
    literal bytes in the raw PDF -- decode every `stream ... endstream` block
    and search that instead.

    Flate data is not stripped: its last byte is binary and is a CR or LF about
    one time in 128, so stripping the line end before `endstream` truncated
    those streams and the test failed at random. `decompressobj` stops at the
    end of the zlib stream and leaves the line end as unused data."""
    parts = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", content, re.DOTALL):
        raw = match.group(1)
        for attempt in (
            lambda b: zlib.decompressobj().decompress(b),
            lambda b: zlib.decompress(base64.a85decode(b.strip().rstrip(b"~>"))),
            lambda b: base64.a85decode(b.strip().rstrip(b"~>")),
        ):
            try:
                parts.append(attempt(raw))
                break
            except (zlib.error, binascii.Error, ValueError):
                continue
        else:
            parts.append(raw)
    return b"".join(parts)


def test_report_returns_a_pdf(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    chemical = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )

    response = client.get(
        "/chem_inventory/reports/chemical-list", headers=chem_manager_headers
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
    assert chemical["chemical_number"].encode() in _pdf_text(response.content)


def test_report_honours_the_active_filter(
    client, seeded_chem_inventory_config, chem_manager_headers, chem_storage_location_id
):
    active_chem = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    archived_chem = _create(
        client, chem_manager_headers, storage_location_id=chem_storage_location_id
    )
    archive_resp = client.post(
        f"/chem_inventory/chemicals/{archived_chem['id']}/archive",
        headers=chem_manager_headers,
    )
    assert archive_resp.status_code == 200, archive_resp.text

    active_only = client.get(
        "/chem_inventory/reports/chemical-list?active=true",
        headers=chem_manager_headers,
    )
    assert active_only.status_code == 200, active_only.text
    active_text = _pdf_text(active_only.content)
    assert active_chem["chemical_number"].encode() in active_text
    assert archived_chem["chemical_number"].encode() not in active_text

    archived_only = client.get(
        "/chem_inventory/reports/chemical-list?active=false",
        headers=chem_manager_headers,
    )
    assert archived_only.status_code == 200, archived_only.text
    archived_text = _pdf_text(archived_only.content)
    assert archived_chem["chemical_number"].encode() in archived_text
    assert active_chem["chemical_number"].encode() not in archived_text


def test_report_requires_chem_inventory_access(
    client, seeded_chem_inventory_config, chem_outsider_headers
):
    response = client.get(
        "/chem_inventory/reports/chemical-list", headers=chem_outsider_headers
    )
    assert response.status_code == 403, response.text
