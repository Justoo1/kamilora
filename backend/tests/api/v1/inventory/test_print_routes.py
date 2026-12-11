"""The Print buttons' PDF routes must not look like downloads.

Internet Download Manager (and its browser integration) aborts a page's
fetch() for any URL ending in .pdf or any response naming a filename in
Content-Disposition, and the Print button then fails with no status. The
`/print` routes are what the frontend calls; they return the PDF bytes with
neither. The old `.pdf` paths were removed.
"""

import pytest

PRINT_ROUTES = [
    "/inventory/valuation/report/print",
    "/inventory/valuation/reconciliation/print",
    "/inventory/moves/print",
]


@pytest.mark.parametrize("path", PRINT_ROUTES)
def test_print_route_returns_pdf_without_content_disposition(
    client, inventory_admin_headers, path
):
    resp = client.get(f"{path}?inline=true", headers=inventory_admin_headers)

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.content.startswith(b"%PDF")
    assert "content-disposition" not in resp.headers


def test_print_route_download_still_names_the_file(client, inventory_admin_headers):
    resp = client.get(
        "/inventory/valuation/report/print?inline=false",
        headers=inventory_admin_headers,
    )

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-disposition"] == (
        'attachment; filename="inventory-valuation.pdf"'
    )


@pytest.mark.parametrize(
    "path",
    [
        "/inventory/valuation/report.pdf",
        "/inventory/valuation/reconciliation.pdf",
        "/inventory/moves.pdf",
    ],
)
def test_legacy_pdf_paths_are_gone(client, inventory_admin_headers, path):
    """A .pdf URL is exactly what download managers intercept — don't bring it back."""
    resp = client.get(path, headers=inventory_admin_headers)

    assert resp.status_code == 404
