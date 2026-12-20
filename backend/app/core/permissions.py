import importlib
import pkgutil
from pathlib import Path

from sqlalchemy.orm import Session

from api.v1.security_groups.models import SecurityGroup

from .loggers import logger

# PERMISSIONS format

# APP_PERMISSIONS = {
#     "app_name": {
#        "role_name": ["permission1", "permission2", ...],
#     }
# }

MERGED_PERMISSIONS = {}


def collect_app_permissions(package_name: str = "api.v1") -> dict:
    """
    Scan all modules under api.v1 and collect APP_PERMISSIONS
    from permissions.py files.
    """

    merged_permissions = {}

    package = importlib.import_module(package_name)
    package_path = Path(package.__file__).parent

    for module_info in pkgutil.walk_packages(
        [str(package_path)], prefix=f"{package_name}."
    ):
        if module_info.name.endswith(".permissions"):
            module = importlib.import_module(module_info.name)

            if hasattr(module, "APP_PERMISSIONS"):
                app_permissions = module.APP_PERMISSIONS

                for app_name, roles in app_permissions.items():
                    if app_name not in merged_permissions:
                        merged_permissions[app_name] = {}

                    for role, perms in roles.items():
                        merged_permissions[app_name][role] = list(set(perms))

    global MERGED_PERMISSIONS
    MERGED_PERMISSIONS = merged_permissions

    return merged_permissions


def collect_default_groups(package_name: str = "api.v1") -> dict:
    """
    Scan all modules under api.v1 and collect the optional DEFAULT_GROUPS
    dict from permissions.py files — {app_name: [group_name, ...]} — naming
    which of that app's groups every user should automatically belong to.
    """

    merged_defaults = {}

    package = importlib.import_module(package_name)
    package_path = Path(package.__file__).parent

    for module_info in pkgutil.walk_packages(
        [str(package_path)], prefix=f"{package_name}."
    ):
        if module_info.name.endswith(".permissions"):
            module = importlib.import_module(module_info.name)

            if hasattr(module, "DEFAULT_GROUPS"):
                for app_name, group_names in module.DEFAULT_GROUPS.items():
                    merged_defaults.setdefault(app_name, set()).update(group_names)

    return merged_defaults


# A companion group carries ``read`` and nothing else. Startup refuses a
# wider one, so no module can hand out create/update/delete by implication.
COMPANION_ALLOWED_VERBS = frozenset({"read"})


def collect_companion_groups(package_name: str = "api.v1") -> dict[str, dict]:
    """
    Scan all modules under api.v1 and collect the optional COMPANION_GROUPS
    list from permissions.py files — [(app_name, group_name), ...] — the
    read-only groups every user gets along with any grant that opens the
    module, so one grant opens the whole module (the employee list loads
    departments, the RFQ form picks vendors and products, ...).

    Which grants open the module is the module's optional OPENS_WITH list
    of app names, defaulting to the keys of its own APP_PERMISSIONS. A split
    module spells it out (HR: the five apps on the launcher card, not the
    training ones, so a Trainee stays narrow).

    Returns {module_name: {"opens_with": set[str], "grants": [(app, group)]}}.
    """

    companions: dict[str, dict] = {}

    package = importlib.import_module(package_name)
    package_path = Path(package.__file__).parent

    for module_info in pkgutil.walk_packages(
        [str(package_path)], prefix=f"{package_name}."
    ):
        if not module_info.name.endswith(".permissions"):
            continue
        module = importlib.import_module(module_info.name)
        grants = getattr(module, "COMPANION_GROUPS", None)
        if not grants:
            continue
        module_name = module_info.name.split(".")[-2]
        opens_with = getattr(module, "OPENS_WITH", None) or list(
            getattr(module, "APP_PERMISSIONS", {}).keys()
        )
        companions[module_name] = {
            "opens_with": set(opens_with),
            "grants": [(app, group) for app, group in grants],
        }

    return companions


def validate_companion_groups(
    app_permissions: dict, companions: dict[str, dict]
) -> None:
    """Refuse a COMPANION_GROUPS declaration that names an unknown app or
    group, or a group that is more than read-only. Raised at startup, so a
    bad declaration never reaches an environment."""
    errors: list[str] = []
    for module, spec in sorted(companions.items()):
        for app in sorted(spec["opens_with"]):
            if app not in app_permissions:
                errors.append(f"{module}: OPENS_WITH names unknown app '{app}'")
        for app, group in spec["grants"]:
            roles = app_permissions.get(app)
            if roles is None or group not in roles:
                errors.append(
                    f"{module}: companion '{group}' ({app}) is not a declared group"
                )
                continue
            extra = set(roles[group]) - COMPANION_ALLOWED_VERBS
            if extra:
                errors.append(
                    f"{module}: companion '{group}' ({app}) carries "
                    f"{sorted(extra)}; companions are read-only"
                )
    if errors:
        raise ValueError("Invalid COMPANION_GROUPS:\n  " + "\n  ".join(errors))


def collect_group_links(
    package_name: str = "api.v1",
) -> dict[str, list[tuple[tuple[str, str], tuple[str, str]]]]:
    """
    Scan all modules under api.v1 and collect the optional GROUP_LINKS list
    from permissions.py files: [((app, group), (app, group)), ...], "whoever
    is granted the first group gets the second with it".

    A companion group opens a module's own screens and is read-only by rule.
    A link is the other case: two modules that are one job, where a named
    group in one cannot do its work without a named working group in the
    other. Test System Management's records are entered in Veterinary Care,
    so a Test System User is a Veterinary User. Spelled out pair by pair, so
    nothing wider than what is written is ever handed out, and declared by
    the module whose group is given (it is the one that depends on the other).

    Returns {module_name: [(source_key, target_key), ...]}.
    """
    links: dict[str, list] = {}
    package = importlib.import_module(package_name)
    package_path = Path(package.__file__).parent
    for module_info in pkgutil.walk_packages(
        [str(package_path)], prefix=f"{package_name}."
    ):
        if not module_info.name.endswith(".permissions"):
            continue
        module = importlib.import_module(module_info.name)
        declared = getattr(module, "GROUP_LINKS", None)
        if not declared:
            continue
        links[module_info.name.split(".")[-2]] = [
            (tuple(source), tuple(target)) for source, target in declared
        ]
    return links


def validate_group_links(app_permissions: dict, links: dict[str, list]) -> None:
    """Refuse a GROUP_LINKS declaration that names an unknown group, links a
    group to itself, or hands out a group of another module than the one
    declaring it. Raised at startup."""
    errors: list[str] = []
    for module, pairs in sorted(links.items()):
        for source, target in pairs:
            for app, group in (source, target):
                if group not in app_permissions.get(app, {}):
                    errors.append(
                        f"{module}: link names '{group}' ({app}), not a declared group"
                    )
            if source == target:
                errors.append(f"{module}: '{source[1]}' ({source[0]}) linked to itself")
            if target[0] != module:
                errors.append(
                    f"{module}: link hands out '{target[1]}' ({target[0]}); a module "
                    "links only to its own groups"
                )
    if errors:
        raise ValueError("Invalid GROUP_LINKS:\n  " + "\n  ".join(errors))


def sync_security_groups(db: Session):
    """
    Creates or updates security groups and permissions on app startup.
    - New groups are created automatically
    - Existing groups have their permissions updated if changed
    - Orphan groups (removed from config) are logged but not deleted
    """
    logger.info("Syncing security groups...")

    created = []
    updated = []
    unchanged = []

    APP_PERMISSIONS = collect_app_permissions()
    default_groups = collect_default_groups()
    validate_companion_groups(APP_PERMISSIONS, collect_companion_groups())
    validate_group_links(APP_PERMISSIONS, collect_group_links())

    for app_name, groups in APP_PERMISSIONS.items():
        for group_name, permissions in groups.items():
            permissions_str = ",".join(sorted(permissions))
            is_default = group_name in default_groups.get(app_name, set())

            # find existing group by name and app_name (unique constraint)
            existing = (
                db.query(SecurityGroup)
                .filter(
                    SecurityGroup.name == group_name,
                    SecurityGroup.app_name == app_name,
                    SecurityGroup.company_id.is_(None),
                )
                .first()
            )

            if not existing:
                # Create new group
                new_group = SecurityGroup(
                    name=group_name,
                    app_name=app_name,
                    permissions=permissions_str,
                    is_default=is_default,
                )
                db.add(new_group)
                created.append(group_name)

            else:
                # Update permissions/default-flag if changed
                perms_changed = existing.permissions != permissions_str
                default_changed = existing.is_default != is_default

                if perms_changed:
                    old_perms = existing.permissions
                    existing.permissions = permissions_str
                    updated.append(f"{group_name}: [{old_perms}] → [{permissions_str}]")
                if default_changed:
                    existing.is_default = is_default
                    if not perms_changed:
                        updated.append(f"{group_name}: is_default → {is_default}")
                if not perms_changed and not default_changed:
                    unchanged.append(group_name)

    db.commit()

    # Groups with no company that the apps don't declare were made by an
    # administrator before many schools shared a database (Phase 15). With
    # one company they are its own; with several there is no telling whose,
    # so they stay shared and are logged as orphans.
    config_pairs = {
        (app_name, group_name)
        for app_name, groups in APP_PERMISSIONS.items()
        for group_name in groups
    }
    shared = db.query(SecurityGroup).filter(SecurityGroup.company_id.is_(None)).all()
    orphan_rows = [g for g in shared if (g.app_name, g.name) not in config_pairs]
    if orphan_rows:
        from api.v1.company.models import Company

        company_ids = [row[0] for row in db.query(Company.id).limit(2).all()]
        if len(company_ids) == 1:
            for g in orphan_rows:
                g.company_id = company_ids[0]
            db.commit()
            logger.info(
                "  ✓ Gave %d administrator-made group(s) to the only company",
                len(orphan_rows),
            )
            orphan_rows = []
    orphans = [g.name for g in orphan_rows]

    # Summary log
    if created:
        logger.info(f"  ✓ Created  : {created}")
    if updated:
        logger.info(f"  ✓ Updated  : {updated}")
    if unchanged:
        logger.info(f"  - Unchanged: {unchanged}")
    if orphans:
        logger.warning(f"⚠ Orphans (in DB but not in config): {orphans}")

    logger.info("Security group sync complete.")
