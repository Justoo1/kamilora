"""Which apps a company uses: Settings → Apps, under the deployment's ceiling.

Two layers decide which apps appear in the launcher:

1. ``config.ENABLED_APPS``, the deployment ceiling: what this server offers at
   all. ``None`` means every app.
2. ``Company.installed_apps``, what the company has chosen to use from that
   offer (Settings → Apps). ``None`` means every app the deployment offers, so
   a company that never opened the page keeps everything it had. Its plan's
   apps narrow it (Phase 15, ``narrow_by_plan``): read the company layer
   through ``company/services.installed_apps_for``, never the column alone.

App ids are the frontend launcher ids (``frontend/lib/apps-registry.ts``
``AppModule.id``, e.g. ``"sop-tracker"``), the same id space as
``ENABLED_APPS``, not the underscored permission app names.

``CORE_APPS`` cannot be uninstalled: without Settings an administrator could
lock themselves out of the page that turns apps back on. The ceiling still
applies to them, as it always has (``ENABLED_APPS`` has no implicit
exemptions).
"""

import re

CORE_APPS: tuple[str, ...] = ("dashboard", "settings")

# Launcher ids are lowercase words joined by "-" or "_" ("sop-tracker",
# "chem_inventory"). Anything else is a typo, not an app.
_APP_ID = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")


class InvalidAppId(ValueError):
    """An installed-apps list named something that is not an app id."""


def clean_installed_apps(values: list[str] | None) -> list[str] | None:
    """Normalise a company's installed-apps list for storage.

    ``None`` stays ``None`` (every offered app). Otherwise ids are trimmed,
    lower-cased, de-duplicated and sorted, and the core apps are always
    included. Raises ``InvalidAppId`` naming the first bad id.
    """
    if values is None:
        return None
    cleaned: set[str] = set(CORE_APPS)
    for raw in values:
        app_id = (raw or "").strip().lower()
        if not app_id:
            continue
        if not _APP_ID.match(app_id):
            raise InvalidAppId(f"'{raw}' is not an app id")
        cleaned.add(app_id)
    return sorted(cleaned)


def narrow_by_plan(
    installed: list[str] | None, plan_apps: list[str] | None
) -> list[str] | None:
    """The company's choice narrowed by its plan's apps (Phase 15). ``None``
    plan = no narrowing; the core apps always stay."""
    if plan_apps is None:
        return installed
    allowed = set(plan_apps) | set(CORE_APPS)
    if installed is None:
        return sorted(allowed)
    return sorted(set(installed) & allowed)


def effective_enabled_apps(
    ceiling: list[str] | None, installed: list[str] | None
) -> list[str] | None:
    """The apps a company's users are offered: the deployment ceiling narrowed
    by the company's installed list. ``None`` = no restriction at either level.
    """
    if installed is None:
        return ceiling
    chosen = set(installed) | set(CORE_APPS)
    if ceiling is None:
        return sorted(chosen)
    return [app for app in ceiling if app in chosen]


def app_enabled(
    app_id: str, ceiling: list[str] | None, installed: list[str] | None
) -> bool:
    """Whether one app is offered to a company's users."""
    apps = effective_enabled_apps(ceiling, installed)
    return apps is None or app_id in apps
