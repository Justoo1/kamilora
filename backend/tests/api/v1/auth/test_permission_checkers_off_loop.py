"""The permission checkers are async dependencies (Chatter and attachments
await them directly), so their database work must run in a worker thread.

On the event loop, a pooled checkout blocks the whole server while the pool is
busy, and every other request gives its connection back through the loop: a
burst of more than 15 requests (opening a few tabs) froze staging until the
pool timed out (2026-12-03).
"""

import asyncio
import uuid

import pytest
from fastapi import HTTPException

from api.v1.auth.dependencies import (
    require_any_permission,
    require_permission,
    require_permission_for_path_app,
)
from api.v1.auth.schemas import TokenData


class _SpyDb:
    """Records whether each query ran on the event loop's thread, then stops
    the check with a 401 (no real database needed)."""

    def __init__(self):
        self.on_loop: list[bool] = []

    def query(self, *_args, **_kwargs):
        try:
            asyncio.get_running_loop()
            self.on_loop.append(True)
        except RuntimeError:
            self.on_loop.append(False)
        raise HTTPException(status_code=401, detail="stop")


class _Request:
    method = "GET"

    class url:  # noqa: N801 - mimics starlette's request.url
        path = "/x"


@pytest.mark.parametrize(
    "call",
    [
        lambda db, me: require_permission("products", ["read"])(
            request=_Request(), current_user=me, db=db
        ),
        lambda db, me: require_permission_for_path_app(["read"])(
            app_name="products", request=_Request(), current_user=me, db=db
        ),
        lambda db, me: require_any_permission(("products", ["read"]))(
            request=_Request(), current_user=me, db=db
        ),
    ],
    ids=[
        "require_permission",
        "require_permission_for_path_app",
        "require_any_permission",
    ],
)
def test_permission_checkers_query_off_the_event_loop(call):
    db = _SpyDb()
    me = TokenData(user_id=uuid.uuid4(), email="someone@example.com")

    with pytest.raises(HTTPException):
        asyncio.run(call(db, me))

    assert db.on_loop == [False]
