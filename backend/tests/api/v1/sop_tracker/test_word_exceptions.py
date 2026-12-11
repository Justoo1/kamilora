import uuid


def test_list_word_exceptions_needs_configure(client, sop_user_headers):
    """Word exceptions are title-casing configuration, and the config page is
    their only consumer — so the whole surface sits behind `configure`, which a
    Document User does not hold."""
    response = client.get("/sop_tracker/word_exceptions/", headers=sop_user_headers)
    assert response.status_code == 403, response.text


def test_list_word_exceptions_as_sop_admin(client, sop_admin_headers):
    response = client.get("/sop_tracker/word_exceptions/", headers=sop_admin_headers)
    assert response.status_code == 200, response.text
    assert isinstance(response.json(), list)


def test_create_word_exception_as_sop_admin(client, sop_admin_headers):
    word = f"abc{uuid.uuid4().hex[:6]}"
    response = client.post(
        "/sop_tracker/word_exceptions/",
        json={"word": word},
        headers=sop_admin_headers,
    )
    assert response.status_code == 201, response.text
    assert response.json()["word"] == word


def test_create_word_exception_as_sop_user_403(client, sop_user_headers):
    response = client.post(
        "/sop_tracker/word_exceptions/",
        json={"word": f"nope{uuid.uuid4().hex[:6]}"},
        headers=sop_user_headers,
    )
    assert response.status_code == 403, response.text


def test_create_duplicate_word_409(client, sop_admin_headers):
    word = f"dup{uuid.uuid4().hex[:6]}"
    first = client.post(
        "/sop_tracker/word_exceptions/",
        json={"word": word},
        headers=sop_admin_headers,
    )
    assert first.status_code == 201, first.text

    second = client.post(
        "/sop_tracker/word_exceptions/",
        json={"word": word},
        headers=sop_admin_headers,
    )
    assert second.status_code == 409, second.text
    assert "already exists" in second.json()["message"]


def test_delete_word_exception_as_sop_admin(client, sop_admin_headers):
    word = f"del{uuid.uuid4().hex[:6]}"
    created = client.post(
        "/sop_tracker/word_exceptions/",
        json={"word": word},
        headers=sop_admin_headers,
    )
    assert created.status_code == 201, created.text
    exception_id = created.json()["id"]

    response = client.delete(
        f"/sop_tracker/word_exceptions/{exception_id}", headers=sop_admin_headers
    )
    assert response.status_code == 204, response.text


def test_delete_word_exception_as_sop_user_403(
    client, sop_admin_headers, sop_user_headers
):
    word = f"del{uuid.uuid4().hex[:6]}"
    created = client.post(
        "/sop_tracker/word_exceptions/",
        json={"word": word},
        headers=sop_admin_headers,
    )
    assert created.status_code == 201, created.text
    exception_id = created.json()["id"]

    response = client.delete(
        f"/sop_tracker/word_exceptions/{exception_id}", headers=sop_user_headers
    )
    assert response.status_code == 403, response.text
