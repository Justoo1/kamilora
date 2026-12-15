"""Pages: the draft an editor works on, publishing, and earlier versions.

A page holds two copies of its blocks. Saving writes the draft, as often
as the editor likes (it saves by itself while someone works), and the
public keeps seeing the published copy until someone with ``publish``
publishes. Each publish keeps a numbered version, and its audit entry says
what changed since the last one; the saves in between are not logged one
by one, because nothing public changed.
"""

from uuid import UUID

from sqlalchemy import String, cast, func
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error

from .. import sources
from ..blocks import (
    BLOCK_LABELS,
    dump_blocks,
    form_ids_in,
    media_ids_in,
    sources_in,
)
from ..models import PageStatus, WebForm, WebPage, WebPageVersion
from ..schemas import (
    BulkDeleteFailure,
    BulkDeleteResult,
    PageContent,
    PageCreate,
    PageListItem,
    PageOut,
    PageUpdate,
    PageVersionItem,
    PageVersionOut,
)
from . import redirects
from .common import (
    changes_text,
    conflict,
    find_site,
    many_text,
    media_file_or_none,
    media_map,
    media_rows,
    needs_publish_message,
    not_found,
    note,
    now,
    require_media,
    require_site,
    site_note,
    site_url,
    slug_for,
    user_ref,
)

RES_MODEL = "web_pages"

PAGE_SORT_COLUMNS = {
    "title": func.lower(WebPage.title),
    "slug": func.lower(WebPage.slug),
    "status": WebPage.status,
    "published_at": WebPage.published_at,
    "updated_at": WebPage.updated_at,
}

#: Filters the list offers beside the two statuses.
PAGE_FILTERS = ("draft", "published", "changed")


def page_path(page: WebPage) -> str:
    return "/" if page.is_home else f"/{page.slug}"


def is_public(page: WebPage) -> bool:
    return page.status == PageStatus.published and page.published_content is not None


# ── Reading ───────────────────────────────────────────────────────────────────


def pages_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    status: str | None = None,
    sort: str | None = None,
):
    query = db.query(WebPage).filter(WebPage.company_id == company_id)
    if status == "draft":
        query = query.filter(WebPage.status == PageStatus.draft)
    elif status == "published":
        query = query.filter(WebPage.status == PageStatus.published)
    elif status == "changed":
        query = query.filter(
            WebPage.status == PageStatus.published,
            WebPage.has_unpublished_changes.is_(True),
        )
    search = ilike_any(q, WebPage.title, WebPage.slug)
    if search is not None:
        query = query.filter(search)
    return apply_sort(
        query,
        sort,
        PAGE_SORT_COLUMNS,
        # Home first, then by title: the order a site's pages are thought of.
        default=[WebPage.is_home.desc(), func.lower(WebPage.title)],
        tiebreak=WebPage.id,
    )


def list_item(page: WebPage) -> PageListItem:
    return PageListItem(
        id=page.id,
        title=page.title,
        slug=page.slug,
        path=page_path(page),
        is_home=page.is_home,
        status=page.status,
        has_unpublished_changes=page.has_unpublished_changes,
        block_count=len(page.draft_content or []),
        published_at=page.published_at,
        updated_at=page.updated_at,
        updated_by=user_ref(page.updated_by),
    )


def decorate(rows: list[WebPage]) -> list[PageListItem]:
    return [list_item(row) for row in rows]


def get_page(db: Session, page_id: UUID, company_id: UUID) -> WebPage:
    page = (
        db.query(WebPage)
        .filter(WebPage.id == page_id, WebPage.company_id == company_id)
        .first()
    )
    if page is None:
        raise not_found("Page")
    return page


def page_out(db: Session, page: WebPage) -> PageOut:
    version_count = (
        db.query(func.count(WebPageVersion.id))
        .filter(WebPageVersion.page_id == page.id)
        .scalar()
    )
    return PageOut(
        **list_item(page).model_dump(),
        draft_content=page.draft_content or [],
        media=media_map(db, page.company_id, media_ids_in(page.draft_content)),
        seo_title=page.seo_title,
        seo_description=page.seo_description,
        share_image=media_file_or_none(page.share_media),
        no_index=page.no_index,
        published_by=user_ref(page.published_by),
        version_count=version_count or 0,
        public_url=(
            site_url(db, page.company_id, page_path(page)) if is_public(page) else None
        ),
    )


def page_options(db: Session, company_id: UUID) -> list[dict]:
    """Every page, for the link and menu pickers."""
    rows = (
        db.query(WebPage)
        .filter(WebPage.company_id == company_id)
        .order_by(WebPage.is_home.desc(), func.lower(WebPage.title), WebPage.id)
        .all()
    )
    return [
        {
            "id": str(row.id),
            "title": row.title,
            "path": page_path(row),
            "is_public": is_public(row),
        }
        for row in rows
    ]


# ── Creating ──────────────────────────────────────────────────────────────────


def create_page(
    db: Session, data: PageCreate, *, company_id: UUID, actor_id: UUID
) -> PageOut:
    require_site(db, company_id)
    content: list[dict] = []
    origin = ""
    if data.copy_of is not None:
        original = get_page(db, data.copy_of, company_id)
        content = _fresh_ids(original.draft_content or [])
        origin = f" as a copy of '{original.title}'"
    elif data.template:
        from .starter import page_template

        content = page_template(db, company_id, data.template)
        origin = " from a ready-made layout"
    page = WebPage(
        company_id=company_id,
        title=data.title,
        slug=slug_for(
            db,
            WebPage,
            company_id,
            given=data.slug,
            title=data.title,
            fallback="page",
            what="page",
        ),  # fmt: skip
        is_home=not _has_pages(db, company_id),
        draft_content=content,
        has_unpublished_changes=True,
        updated_by_id=actor_id,
    )
    db.add(page)
    safe_flush(db)
    note(
        db, res_model=RES_MODEL, res_id=page.id, company_id=company_id,
        actor_id=actor_id, body=f"Page created{origin}.",
    )  # fmt: skip
    db.refresh(page)
    return page_out(db, page)


def _has_pages(db: Session, company_id: UUID) -> bool:
    return (
        db.query(WebPage.id).filter(WebPage.company_id == company_id).first()
        is not None
    )


def _fresh_ids(content: list[dict]) -> list[dict]:
    """A copy of some blocks with new ids, so two pages never share one."""
    import secrets

    return [{**block, "id": secrets.token_urlsafe(9)} for block in content]


# ── Settings ──────────────────────────────────────────────────────────────────

_SETTING_LABELS = {
    "title": "Title",
    "slug": "Address",
    "seo_title": "Search title",
    "seo_description": "Search description",
    "no_index": "Hidden from search engines",
}


def update_page(
    db: Session, page_id: UUID, data: PageUpdate, *, company_id: UUID, actor_id: UUID
) -> PageOut:
    page = get_page(db, page_id, company_id)
    values = data.model_dump(exclude_unset=True)
    changes: list[tuple[str, object, object]] = []
    old_path = page_path(page)
    was_public = is_public(page)

    for field in ("title", "slug"):
        if field in values and values[field] is None:
            raise field_error(field, f"{_SETTING_LABELS[field]} is required.")

    if "slug" in values and values["slug"] != page.slug:
        values["slug"] = slug_for(
            db, WebPage, company_id, given=values["slug"], title=page.title,
            fallback="page", what="page", exclude_id=page.id,
        )  # fmt: skip

    if "share_media_id" in values:
        require_media(db, company_id, values["share_media_id"], field="share_media_id")
        if values["share_media_id"] != page.share_media_id:
            changes.append(
                (
                    "Sharing picture",
                    page.share_media.file_name if page.share_media else None,
                    _media_name(db, company_id, values["share_media_id"]),
                )
            )
            page.share_media_id = values["share_media_id"]

    for field, label in _SETTING_LABELS.items():
        if field in values and values[field] != getattr(page, field):
            changes.append((label, getattr(page, field), values[field]))
            setattr(page, field, values[field])

    if "is_home" in values and values["is_home"] != page.is_home:
        if not values["is_home"]:
            raise field_error(
                "is_home",
                "A site needs a home page. Make another page the home page instead.",
            )
        previous = (
            db.query(WebPage)
            .filter(WebPage.company_id == company_id, WebPage.is_home.is_(True))
            .first()
        )
        site = find_site(db, company_id)
        if site is not None and site.is_published and not is_public(page):
            raise field_error(
                "is_home", "Publish this page before making it the home page."
            )
        if previous is not None:
            previous.is_home = False
            # Before this page is flagged: only one home page at a time.
            safe_flush(db)
            if is_public(previous):
                redirects.taken_back(db, company_id, page_path(previous))
        page.is_home = True
        changes.append(("Home page", False, True))

    if not changes:
        return page_out(db, page)

    new_path = page_path(page)
    if was_public and new_path != old_path:
        # The home address always has a page, so only a named address moves.
        if old_path != "/":
            redirects.moved(db, company_id, old_path, new_path)
        redirects.taken_back(db, company_id, new_path)
    page.updated_by_id = actor_id
    safe_flush(db)
    note(
        db, res_model=RES_MODEL, res_id=page.id, company_id=company_id,
        actor_id=actor_id, body=changes_text(changes),
    )  # fmt: skip
    db.refresh(page)
    return page_out(db, page)


def _media_name(db: Session, company_id: UUID, media_id: UUID | None) -> str | None:
    if media_id is None:
        return None
    row = media_rows(db, company_id, [media_id]).get(media_id)
    return row.file_name if row else None


# ── The draft ─────────────────────────────────────────────────────────────────


def check_references(db: Session, company_id: UUID, content: list[dict]) -> None:
    """Everything the blocks point at exists: files, forms, live content."""
    wanted_media = media_ids_in(content)
    found_media = {str(k) for k in media_rows(db, company_id, wanted_media)}
    if wanted_media - found_media:
        raise field_error(
            "content",
            "A picture or file on this page is no longer in the media library. "
            "Choose another one.",
        )
    wanted_forms = form_ids_in(content)
    if wanted_forms:
        found_forms = {
            str(row[0])
            for row in db.query(WebForm.id).filter(
                WebForm.company_id == company_id,
                cast(WebForm.id, String).in_(wanted_forms),
            )
        }
        if wanted_forms - found_forms:
            raise field_error(
                "content", "A form on this page no longer exists. Choose another one."
            )
    offered = {source.key for source in sources.available_sources(db, company_id)}
    missing = sources_in(content) - offered
    if missing:
        raise field_error(
            "content",
            "This page shows live content that is not available: "
            + ", ".join(sorted(missing))
            + ".",
        )


def save_content(
    db: Session,
    page_id: UUID,
    data: PageContent,
    *,
    company_id: UUID,
    actor_id: UUID,
) -> PageOut:
    page = get_page(db, page_id, company_id)
    if (
        data.base_updated_at is not None
        and page.updated_at is not None
        and abs((page.updated_at - data.base_updated_at).total_seconds()) > 0.001
        and page.updated_by_id != actor_id
    ):
        raise conflict(
            "Someone else has changed this page since you opened it. Reload "
            "the page to see their changes before saving yours."
        )
    content = dump_blocks(data.content)
    check_references(db, company_id, content)
    if content != (page.draft_content or []):
        page.draft_content = content
        page.updated_by_id = actor_id
        # The row's own clock: a save that only reorders must still move it.
        page.updated_at = now()
    page.has_unpublished_changes = content != page.published_content
    safe_commit(db)
    db.refresh(page)
    return page_out(db, page)


def discard_draft(
    db: Session, page_id: UUID, *, company_id: UUID, actor_id: UUID
) -> PageOut:
    """Throw the draft away and go back to what is public."""
    page = get_page(db, page_id, company_id)
    if page.published_content is None:
        raise conflict(
            "This page has never been published, so there is nothing to go back to."
        )
    page.draft_content = page.published_content
    page.has_unpublished_changes = False
    page.updated_by_id = actor_id
    page.updated_at = now()
    safe_flush(db)
    note(
        db, res_model=RES_MODEL, res_id=page.id, company_id=company_id,
        actor_id=actor_id, body="Draft changes discarded; the draft matches the published page again.",
    )  # fmt: skip
    db.refresh(page)
    return page_out(db, page)


# ── Publishing ────────────────────────────────────────────────────────────────


def diff_summary(old: list[dict] | None, new: list[dict]) -> str:
    """What changed between two lists of blocks, in a sentence."""
    old = old or []
    old_by_id = {b.get("id"): b for b in old}
    new_by_id = {b.get("id"): b for b in new}

    def names(blocks: list[dict]) -> str:
        counts: dict[str, int] = {}
        for block in blocks:
            label = BLOCK_LABELS.get(block.get("type", ""), "Block")
            counts[label] = counts.get(label, 0) + 1
        return ", ".join(
            label if n == 1 else f"{label} ×{n}" for label, n in counts.items()
        )

    added = [b for b in new if b.get("id") not in old_by_id]
    removed = [b for b in old if b.get("id") not in new_by_id]
    changed = [
        b for b in new if b.get("id") in old_by_id and old_by_id[b.get("id")] != b
    ]
    kept_old = [b.get("id") for b in old if b.get("id") in new_by_id]
    kept_new = [b.get("id") for b in new if b.get("id") in old_by_id]
    parts = []
    if added:
        parts.append(f"added {names(added)}")
    if removed:
        parts.append(f"removed {names(removed)}")
    if changed:
        parts.append(f"changed {names(changed)}")
    if kept_old != kept_new:
        parts.append("reordered the blocks")
    return "; ".join(parts) if parts else "no changes to the blocks"


def publish_page(
    db: Session, page_id: UUID, *, company_id: UUID, actor_id: UUID
) -> PageOut:
    page = get_page(db, page_id, company_id)
    content = page.draft_content or []
    if is_public(page) and content == page.published_content:
        raise conflict("There is nothing new to publish on this page.")
    if not any(not block.get("section", {}).get("hidden") for block in content):
        raise conflict(
            "Add at least one block that visitors can see before publishing."
        )
    # Files and forms can be deleted between a save and a publish.
    check_references(db, company_id, content)

    first_time = page.published_content is None
    was_public = is_public(page)
    summary = diff_summary(page.published_content, content)
    number = (
        db.query(func.coalesce(func.max(WebPageVersion.number), 0))
        .filter(WebPageVersion.page_id == page.id)
        .scalar()
    ) + 1
    db.add(
        WebPageVersion(
            company_id=company_id,
            page_id=page.id,
            number=number,
            title=page.title,
            content=content,
            published_by_id=actor_id,
        )
    )
    page.published_content = content
    page.status = PageStatus.published
    page.has_unpublished_changes = False
    page.published_at = now()
    page.published_by_id = actor_id
    if not was_public:
        redirects.taken_back(db, company_id, page_path(page))
    safe_flush(db)
    if first_time:
        body = f"Published (version {number})."
    elif not was_public:
        body = f"Published again (version {number}): {summary}."
    else:
        body = f"Published version {number}: {summary}."
    note(
        db, res_model=RES_MODEL, res_id=page.id, company_id=company_id,
        actor_id=actor_id, body=body,
    )  # fmt: skip
    db.refresh(page)
    return page_out(db, page)


def unpublish_page(
    db: Session, page_id: UUID, reason: str, *, company_id: UUID, actor_id: UUID
) -> PageOut:
    page = get_page(db, page_id, company_id)
    if not is_public(page):
        raise conflict("This page is not published.")
    site = find_site(db, company_id)
    if page.is_home and site is not None and site.is_published:
        raise conflict(
            "This is the home page of a site that is switched on. Make another "
            "page the home page, or switch the site off, before taking it down."
        )
    page.status = PageStatus.draft
    page.has_unpublished_changes = True
    page.updated_by_id = actor_id
    safe_flush(db)
    note(
        db, res_model=RES_MODEL, res_id=page.id, company_id=company_id,
        actor_id=actor_id, body=f"Taken off the site. Reason: {reason}",
    )  # fmt: skip
    db.refresh(page)
    return page_out(db, page)


# ── Versions ──────────────────────────────────────────────────────────────────


def _version_item(row: WebPageVersion) -> PageVersionItem:
    return PageVersionItem(
        id=row.id,
        number=row.number,
        title=row.title,
        block_count=len(row.content or []),
        published_by=user_ref(row.published_by),
        created_at=row.created_at,
    )


def list_versions(
    db: Session, page_id: UUID, company_id: UUID
) -> list[PageVersionItem]:
    page = get_page(db, page_id, company_id)
    rows = (
        db.query(WebPageVersion)
        .filter(WebPageVersion.page_id == page.id)
        .order_by(WebPageVersion.number.desc())
        .all()
    )
    return [_version_item(row) for row in rows]


def _get_version(db: Session, page: WebPage, version_id: UUID) -> WebPageVersion:
    row = (
        db.query(WebPageVersion)
        .filter(WebPageVersion.id == version_id, WebPageVersion.page_id == page.id)
        .first()
    )
    if row is None:
        raise not_found("Version")
    return row


def get_version(
    db: Session, page_id: UUID, version_id: UUID, company_id: UUID
) -> PageVersionOut:
    page = get_page(db, page_id, company_id)
    row = _get_version(db, page, version_id)
    return PageVersionOut(
        **_version_item(row).model_dump(),
        content=row.content or [],
        media=media_map(db, company_id, media_ids_in(row.content)),
    )


def restore_version(
    db: Session, page_id: UUID, version_id: UUID, *, company_id: UUID, actor_id: UUID
) -> PageOut:
    """Put an earlier version back as the draft. The public page changes
    only when that draft is published, so a restore can be looked over first."""
    page = get_page(db, page_id, company_id)
    row = _get_version(db, page, version_id)
    # Drop what no longer exists (a deleted picture or form) so the restored
    # draft can be saved and published.
    content = _without_missing(db, company_id, row.content or [])
    page.draft_content = content
    page.has_unpublished_changes = content != page.published_content
    page.updated_by_id = actor_id
    page.updated_at = now()
    safe_flush(db)
    note(
        db, res_model=RES_MODEL, res_id=page.id, company_id=company_id,
        actor_id=actor_id,
        body=f"Version {row.number} put back as the draft. It is public once published.",
    )  # fmt: skip
    db.refresh(page)
    return page_out(db, page)


def _without_missing(db: Session, company_id: UUID, content: list[dict]) -> list[dict]:
    have_media = {str(k) for k in media_rows(db, company_id, media_ids_in(content))}
    form_ids = form_ids_in(content)
    have_forms = (
        {
            str(row[0])
            for row in db.query(WebForm.id).filter(
                WebForm.company_id == company_id,
                cast(WebForm.id, String).in_(form_ids),
            )
        }
        if form_ids
        else set()
    )
    offered = {source.key for source in sources.available_sources(db, company_id)}

    def scrub(value, key=None):
        if isinstance(value, dict):
            return {k: scrub(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [scrub(item, key) for item in value]
        if isinstance(value, str) and key is not None:
            is_media = key == "media_id" or key.endswith("_media_id")
            if is_media and value not in have_media:
                return None
            if key == "form_id" and value not in have_forms:
                return None
        return value

    kept = []
    for block in content:
        if block.get("type") == "source" and block.get("source") not in offered:
            continue
        block = scrub(block)
        # A gallery picture or a download is nothing without its file.
        if block.get("type") in {"gallery", "downloads"}:
            block["items"] = [i for i in block.get("items", []) if i.get("media_id")]
        section = block.get("section") or {}
        if section.get("background") == "image" and not section.get(
            "background_media_id"
        ):
            block["section"] = {**section, "background": "none"}
        kept.append(block)
    return kept


# ── Deleting ──────────────────────────────────────────────────────────────────


def _delete_problem(db: Session, page: WebPage, can_publish: bool) -> str | None:
    if is_public(page) and not can_publish:
        return needs_publish_message("page")
    if page.is_home:
        others = (
            db.query(WebPage.id)
            .filter(WebPage.company_id == page.company_id, WebPage.id != page.id)
            .first()
        )
        if others is not None:
            return "This is the home page. Make another page the home page first."
        site = find_site(db, page.company_id)
        if site is not None and site.is_published:
            return "This is the only page of a site that is switched on. Switch the site off first."
    return None


def delete_page(
    db: Session, page_id: UUID, *, company_id: UUID, can_publish: bool = True
) -> None:
    page = get_page(db, page_id, company_id)
    problem = _delete_problem(db, page, can_publish)
    if problem:
        raise conflict(problem)
    body = f"Page deleted: {page.title} ({page_path(page)})."
    db.delete(page)
    safe_flush(db)
    site_note(db, company_id, body)


def bulk_delete_pages(
    db: Session, ids: list[UUID], *, company_id: UUID, can_publish: bool = True
) -> BulkDeleteResult:
    rows = (
        db.query(WebPage)
        .filter(WebPage.company_id == company_id, WebPage.id.in_(ids))
        # The home page last, so "delete everything" can clear the others
        # and then say plainly why the home page stays.
        .order_by(WebPage.is_home)
        .all()
    )
    deleted = 0
    gone: list[str] = []
    failed: list[BulkDeleteFailure] = []
    for page in rows:
        problem = _delete_problem(db, page, can_publish)
        if problem:
            failed.append(
                BulkDeleteFailure(id=page.id, label=page.title, reason=problem)
            )
            continue
        gone.append(page.title)
        db.delete(page)
        safe_flush(db)
        deleted += 1
    if gone:
        site_note(db, company_id, many_text("Pages deleted", gone))
    else:
        safe_commit(db)
    return BulkDeleteResult(deleted=deleted, failed=failed)
