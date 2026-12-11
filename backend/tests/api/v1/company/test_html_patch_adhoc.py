def test_admin_can_set_html_terms(client, admin_auth_headers):
    html = "<p><strong>Bold terms</strong></p><ul><li>Item one</li></ul>"
    response = client.patch(
        "/company/update",
        headers=admin_auth_headers,
        data={"default_terms_and_conditions": html},
    )
    assert response.status_code == 200, response.text
    assert response.json()["default_terms_and_conditions"] == html

    refetch = client.get("/company/", headers=admin_auth_headers)
    assert refetch.json()["default_terms_and_conditions"] == html
