"""Checked-in snapshot of everything the auto catalog (Tier 0) exposes.

Any PR that adds, removes or changes an AI-exposed operation — a new canonical
route, a new body field, a permission change, a policy edit — fails here until
the snapshot is regenerated, so the change shows up as a reviewable diff:

    make ai-catalog-snapshot
"""

import json

from api.v1.ai_assistant.catalog_report import SNAPSHOT_PATH
from api.v1.ai_assistant.internal_app import build_internal_app
from api.v1.ai_assistant.tools.catalog import build_catalog, snapshot


def test_auto_catalog_matches_snapshot():
    from api.v1.ai_assistant.internal_app import UNMOUNTED_MODULES

    app = build_internal_app()
    # Checked first: a module that fails to import (e.g. a dependency missing
    # from the image) silently vanishes from the catalog, which would show up
    # below as a baffling diff rather than as what it is.
    assert not UNMOUNTED_MODULES, (
        f"modules failed to mount, so the catalog is incomplete: {UNMOUNTED_MODULES}"
    )
    current = snapshot(build_catalog(app))
    assert SNAPSHOT_PATH.exists(), "no snapshot yet — run `make ai-catalog-snapshot`"
    expected = json.loads(SNAPSHOT_PATH.read_text())
    assert current == expected, (
        "AI-exposed operations changed. Review the diff, then run "
        "`make ai-catalog-snapshot` and commit tests/api/v1/ai_assistant/"
        "snapshots/ai_catalog.json\n" + _diff(expected, current)
    )


def _diff(expected: dict, current: dict) -> str:
    """Unified diff of the two snapshots, so a failure says WHAT changed."""
    import difflib

    return "\n".join(
        difflib.unified_diff(
            json.dumps(expected, indent=2).splitlines(),
            json.dumps(current, indent=2).splitlines(),
            "snapshot",
            "current",
            lineterm="",
            n=2,
        )
    )


def test_denied_modules_never_appear_in_snapshot():
    expected = json.loads(SNAPSHOT_PATH.read_text())
    for denied in ("synapse", "chatter", "users", "security_groups", "user_profiles"):
        assert denied in expected["denied_modules"]
        assert denied not in expected["modules"]
