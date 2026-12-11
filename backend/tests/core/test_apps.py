"""core/apps.py: the deployment ceiling narrowed by a company's installed apps."""

import pytest

from core.apps import (
    CORE_APPS,
    InvalidAppId,
    app_enabled,
    clean_installed_apps,
    effective_enabled_apps,
)


def test_none_stays_none_meaning_every_offered_app():
    assert clean_installed_apps(None) is None


def test_cleaning_trims_lowercases_dedupes_sorts_and_keeps_core_apps():
    cleaned = clean_installed_apps([" Accounting ", "hr", "hr", "", "sop-tracker"])
    assert cleaned == sorted({"accounting", "hr", "sop-tracker", *CORE_APPS})


def test_an_empty_choice_still_keeps_dashboard_and_settings():
    assert clean_installed_apps([]) == sorted(CORE_APPS)


@pytest.mark.parametrize("bad", ["Not An App", "../settings", "app!", "9lives"])
def test_a_non_id_is_refused_by_name(bad):
    with pytest.raises(InvalidAppId, match="is not an app id"):
        clean_installed_apps(["hr", bad])


def test_no_restriction_at_either_level_means_all_apps():
    assert effective_enabled_apps(None, None) is None


def test_company_choice_alone():
    assert effective_enabled_apps(None, ["hr"]) == sorted({"hr", *CORE_APPS})


def test_ceiling_alone_is_the_old_behaviour():
    assert effective_enabled_apps(["settings", "synapse"], None) == [
        "settings",
        "synapse",
    ]


def test_company_cannot_install_past_the_ceiling():
    ceiling = ["dashboard", "settings", "hr", "accounting"]
    assert effective_enabled_apps(ceiling, ["hr", "veterinary"]) == [
        "dashboard",
        "settings",
        "hr",
    ]


def test_ceiling_still_caps_core_apps():
    # ENABLED_APPS has no implicit exemptions; a company list doesn't add any.
    assert effective_enabled_apps(["synapse"], ["synapse"]) == ["synapse"]


def test_app_enabled():
    assert app_enabled("hr", None, None)
    assert app_enabled("hr", None, ["hr"])
    assert not app_enabled("hr", None, ["accounting"])
    assert not app_enabled("hr", ["accounting"], ["hr"])
    assert app_enabled("settings", None, [])
