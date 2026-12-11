"""
Tests for AUTH-14: Permission caching via Redis.

Covers:
- cache.py helper functions (unit tests)
- require_permission() cache miss: DB queried, result stored in cache
- require_permission() cache hit: cache served, setex not called again
- Cache invalidation after update_user_groups (add-to-groups endpoint)
- Cache invalidation inside remove_user_from_group service function
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from core.cache import (
    PERM_CACHE_KEY,
    PERM_CACHE_TTL,
    get_user_groups_cache,
    invalidate_user_groups_cache,
    set_user_groups_cache,
)

# ---------------------------------------------------------------------------
# Unit tests: cache helper functions
# ---------------------------------------------------------------------------


class TestCacheHelpers:
    def test_get_returns_none_on_cache_miss(self):
        mock_redis = MagicMock()
        mock_redis.get.return_value = None
        with patch("core.cache.get_redis", return_value=mock_redis):
            result = get_user_groups_cache("user-1")
        assert result is None
        mock_redis.get.assert_called_once_with("auth:perms:user-1")

    def test_get_returns_parsed_list_on_cache_hit(self):
        groups = [{"app_name": "users", "permissions": "read,write"}]
        mock_redis = MagicMock()
        mock_redis.get.return_value = json.dumps(groups)
        with patch("core.cache.get_redis", return_value=mock_redis):
            result = get_user_groups_cache("user-1")
        assert result == groups

    def test_get_returns_none_on_redis_error(self):
        mock_redis = MagicMock()
        mock_redis.get.side_effect = Exception("Redis unavailable")
        with patch("core.cache.get_redis", return_value=mock_redis):
            result = get_user_groups_cache("user-1")
        assert result is None  # fail open

    def test_set_calls_setex_with_correct_key_ttl_and_payload(self):
        groups = [{"app_name": "users", "permissions": "read"}]
        mock_redis = MagicMock()
        with patch("core.cache.get_redis", return_value=mock_redis):
            set_user_groups_cache("user-2", groups)
        mock_redis.setex.assert_called_once_with(
            "auth:perms:user-2", PERM_CACHE_TTL, json.dumps(groups)
        )

    def test_set_swallows_redis_error(self):
        mock_redis = MagicMock()
        mock_redis.setex.side_effect = Exception("Redis unavailable")
        with patch("core.cache.get_redis", return_value=mock_redis):
            set_user_groups_cache("user-2", [])  # must not raise

    def test_invalidate_calls_delete_with_correct_key(self):
        mock_redis = MagicMock()
        with patch("core.cache.get_redis", return_value=mock_redis):
            invalidate_user_groups_cache("user-3")
        mock_redis.delete.assert_called_once_with("auth:perms:user-3")

    def test_invalidate_swallows_redis_error(self):
        mock_redis = MagicMock()
        mock_redis.delete.side_effect = Exception("Redis unavailable")
        with patch("core.cache.get_redis", return_value=mock_redis):
            invalidate_user_groups_cache("user-3")  # must not raise


# ---------------------------------------------------------------------------
# Integration tests: require_permission() cache miss / hit behaviour
# ---------------------------------------------------------------------------


class TestRequirePermissionCacheMiss:
    def test_db_is_queried_and_cache_is_populated_on_miss(
        self, client, privileged_auth_headers, privileged_user, db
    ):
        """On a cache miss the DB is hit and the result is stored in Redis."""
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == privileged_user["email"]).first()
        expected_key = PERM_CACHE_KEY.format(user_id=user.id)

        mock_redis = MagicMock()
        mock_redis.get.return_value = None  # simulate miss

        with patch("core.cache.get_redis", return_value=mock_redis):
            response = client.get("/users/all", headers=privileged_auth_headers)

        assert response.status_code == 200
        mock_redis.get.assert_called_once_with(expected_key)
        # Cache should have been populated after the DB lookup
        mock_redis.setex.assert_called_once()
        cache_key_used = mock_redis.setex.call_args[0][0]
        ttl_used = mock_redis.setex.call_args[0][1]
        assert cache_key_used == expected_key
        assert ttl_used == PERM_CACHE_TTL


class TestRequirePermissionCacheHit:
    def test_cached_groups_are_used_and_setex_not_called(
        self, client, privileged_auth_headers, privileged_user, db
    ):
        """On a cache hit the response is correct and Redis setex is not called."""
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == privileged_user["email"]).first()
        expected_key = PERM_CACHE_KEY.format(user_id=user.id)

        # Pre-populate cache with valid group data for the "users" app
        cached_groups = [{"app_name": "users", "permissions": "read,write,delete"}]
        mock_redis = MagicMock()
        mock_redis.get.return_value = json.dumps(cached_groups)  # simulate hit

        with patch("core.cache.get_redis", return_value=mock_redis):
            response = client.get("/users/all", headers=privileged_auth_headers)

        assert response.status_code == 200
        mock_redis.get.assert_called_once_with(expected_key)
        mock_redis.setex.assert_not_called()  # no re-population on hit

    def test_forbidden_when_cached_groups_lack_required_permission(
        self, client, auth_headers, verified_user
    ):
        """A cache hit that contains no matching app groups still returns 403."""
        # Cache contains groups for a different app — user has no "users" access
        cached_groups = [{"app_name": "other_app", "permissions": "read"}]
        mock_redis = MagicMock()
        mock_redis.get.return_value = json.dumps(cached_groups)

        with patch("core.cache.get_redis", return_value=mock_redis):
            response = client.get("/users/all", headers=auth_headers)

        assert response.status_code == 403


# ---------------------------------------------------------------------------
# Integration tests: cache invalidation on group changes
# ---------------------------------------------------------------------------


class TestCacheInvalidationOnGroupChange:
    def test_add_to_groups_invalidates_cache(
        self, client, admin_auth_headers, privileged_user, db
    ):
        """Calling add-to-groups (admin only) deletes the target user's cache entry."""
        from api.v1.security_groups.models import SecurityGroup
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == privileged_user["email"]).first()
        user_id = str(user.id)
        group = db.query(SecurityGroup).first()

        mock_redis = MagicMock()
        with patch("core.cache.get_redis", return_value=mock_redis):
            response = client.patch(
                f"/users/add-to-groups/{user_id}",
                json={"group_ids": [str(group.id)]},
                headers=admin_auth_headers,
            )

        assert response.status_code == 200
        mock_redis.delete.assert_called_once_with(
            PERM_CACHE_KEY.format(user_id=user_id)
        )

    def test_remove_user_from_group_service_invalidates_cache(self, db):
        """remove_user_from_group() calls invalidate after removing the group."""

        from api.v1.users.models import User
        from api.v1.users.services import remove_user_from_group

        # Set up: find any existing user with at least one group, or create one
        user = db.query(User).join(User.groups).first()
        if user is None:
            pytest.skip("No user with groups found in test DB")

        group = user.groups[0]

        mock_redis = MagicMock()
        with patch("core.cache.get_redis", return_value=mock_redis):
            remove_user_from_group(user.id, group.id, db)

        mock_redis.delete.assert_called_once_with(
            PERM_CACHE_KEY.format(user_id=user.id)
        )
