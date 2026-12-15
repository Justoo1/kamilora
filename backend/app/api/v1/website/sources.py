"""Live content other apps supply to the public site.

The website imports no business module, yet a school's site should show
its term dates, and a site taking applications an "apply now" panel. So
the app that owns the content registers it here, from its own package:

    register_block_source(
        "school.term_dates",
        label="Term dates",
        description="This year's terms, holidays and breaks.",
        app="school",
        fetch=term_dates,           # (db, company_id) -> dict
    )

An editor then adds it to a page as a block; the public page calls
``fetch`` each time it is built. What ``fetch`` returns is public: it must
hold nothing a stranger should not read. The frontend draws each source in
``components/website/blocks/SourceBlock.tsx`` (one case per key).
"""

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from core.apps import app_enabled
from core.config import config
from core.loggers import logger


@dataclass(frozen=True)
class BlockSource:
    key: str
    label: str
    description: str
    #: The launcher id of the app that owns it; offered only to a company
    #: that has that app.
    app: str
    fetch: Callable[[Session, UUID], dict]
    #: Not offered as a block: facts the website itself reads when it
    #: writes a starter site (a school's motto and founding year).
    hidden: bool = False


BLOCK_SOURCES: dict[str, BlockSource] = {}


def register_block_source(
    key: str,
    *,
    label: str,
    description: str,
    app: str,
    fetch: Callable[[Session, UUID], dict],
    hidden: bool = False,
) -> None:
    BLOCK_SOURCES[key] = BlockSource(key, label, description, app, fetch, hidden)


def _installed(db: Session, company_id: UUID) -> list[str] | None:
    return db.query(Company.installed_apps).filter(Company.id == company_id).scalar()


def available_sources(db: Session, company_id: UUID) -> list[BlockSource]:
    """The sources this company can put on a page, by label."""
    installed = _installed(db, company_id)
    return sorted(
        (
            source
            for source in BLOCK_SOURCES.values()
            if not source.hidden
            and app_enabled(source.app, config.ENABLED_APPS, installed)
        ),
        key=lambda source: source.label.lower(),
    )


def fetch_source(db: Session, company_id: UUID, key: str) -> dict | None:
    """What a source has to show, or None when it is not there any more (its
    app was uninstalled) or it failed: the page then leaves the block out,
    it never fails with it."""
    source = BLOCK_SOURCES.get(key)
    if source is None:
        return None
    if not app_enabled(source.app, config.ENABLED_APPS, _installed(db, company_id)):
        return None
    try:
        return source.fetch(db, company_id)
    except Exception:  # noqa: BLE001 - another app's failure must not take the page down
        logger.exception("website: block source %s failed", key)
        return None
