"""News and announcements.

A post is a draft, scheduled (it goes public at a set time, published by
the beat task ``app.tasks.website.publish_due_posts``) or published. An
editor writes; someone with ``publish`` makes it public.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error

from ..models import PostKind, PostStatus, WebPost
from ..sanitize import html_to_text, is_empty_html
from ..schemas import (
    BulkDeleteFailure,
    BulkDeleteResult,
    PostIn,
    PostListItem,
    PostOut,
    PostPublish,
    PostUpdate,
)
from . import redirects
from .common import (
    changes_text,
    conflict,
    many_text,
    media_file_or_none,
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

RES_MODEL = "web_posts"

KIND_LABELS = {PostKind.news: "News", PostKind.announcement: "Announcement"}
STATUS_LABELS = {
    PostStatus.draft: "Draft",
    PostStatus.scheduled: "Scheduled",
    PostStatus.published: "Published",
}

POST_SORT_COLUMNS = {
    "title": func.lower(WebPost.title),
    "kind": WebPost.kind,
    "status": WebPost.status,
    "published_at": WebPost.published_at,
    "publish_at": WebPost.publish_at,
    "updated_at": WebPost.updated_at,
}


def post_path(post: WebPost) -> str:
    return f"/news/{post.slug}"


def posts_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    status: PostStatus | None = None,
    kind: PostKind | None = None,
    sort: str | None = None,
):
    query = db.query(WebPost).filter(WebPost.company_id == company_id)
    if status is not None:
        query = query.filter(WebPost.status == status)
    if kind is not None:
        query = query.filter(WebPost.kind == kind)
    search = ilike_any(q, WebPost.title, WebPost.excerpt, WebPost.slug)
    if search is not None:
        query = query.filter(search)
    return apply_sort(
        query,
        sort,
        POST_SORT_COLUMNS,
        default=WebPost.updated_at.desc(),
        tiebreak=WebPost.id,
    )


def list_item(post: WebPost) -> PostListItem:
    return PostListItem(
        id=post.id,
        title=post.title,
        slug=post.slug,
        path=post_path(post),
        kind=post.kind,
        excerpt=post.excerpt,
        is_pinned=post.is_pinned,
        status=post.status,
        publish_at=post.publish_at,
        published_at=post.published_at,
        author=user_ref(post.author),
        cover=media_file_or_none(post.cover_media),
        updated_at=post.updated_at,
    )


def decorate(rows: list[WebPost]) -> list[PostListItem]:
    return [list_item(row) for row in rows]


def get_post(db: Session, post_id: UUID, company_id: UUID) -> WebPost:
    post = (
        db.query(WebPost)
        .filter(WebPost.id == post_id, WebPost.company_id == company_id)
        .first()
    )
    if post is None:
        raise not_found("Post")
    return post


def post_out(db: Session, post: WebPost) -> PostOut:
    return PostOut(
        **list_item(post).model_dump(),
        body=post.body or "",
        seo_description=post.seo_description,
        public_url=(
            site_url(db, post.company_id, post_path(post))
            if post.status == PostStatus.published
            else None
        ),
    )


def create_post(
    db: Session, data: PostIn, *, company_id: UUID, actor_id: UUID
) -> PostOut:
    require_site(db, company_id)
    require_media(db, company_id, data.cover_media_id, field="cover_media_id")
    post = WebPost(
        company_id=company_id,
        title=data.title,
        slug=slug_for(
            db,
            WebPost,
            company_id,
            given=data.slug,
            title=data.title,
            fallback="post",
            what="post",
        ),  # fmt: skip
        kind=data.kind,
        excerpt=data.excerpt,
        body=data.body,
        cover_media_id=data.cover_media_id,
        is_pinned=data.is_pinned,
        seo_description=data.seo_description,
        author_id=actor_id,
    )
    db.add(post)
    safe_flush(db)
    note(
        db, res_model=RES_MODEL, res_id=post.id, company_id=company_id,
        actor_id=actor_id, body=f"{KIND_LABELS[post.kind]} created as a draft.",
    )  # fmt: skip
    db.refresh(post)
    return post_out(db, post)


_LABELS = {
    "title": "Title",
    "slug": "Address",
    "excerpt": "Summary",
    "is_pinned": "Pinned",
    "seo_description": "Search description",
}


def update_post(
    db: Session, post_id: UUID, data: PostUpdate, *, company_id: UUID, actor_id: UUID
) -> PostOut:
    post = get_post(db, post_id, company_id)
    values = data.model_dump(exclude_unset=True)
    changes: list[tuple[str, object, object]] = []
    old_path = post_path(post)

    for field in ("title", "slug", "kind"):
        if field in values and values[field] is None:
            raise field_error(field, f"{_LABELS.get(field, 'Type')} is required.")

    if "slug" in values and values["slug"] != post.slug:
        values["slug"] = slug_for(
            db, WebPost, company_id, given=values["slug"], title=post.title,
            fallback="post", what="post", exclude_id=post.id,
        )  # fmt: skip

    if "cover_media_id" in values and values["cover_media_id"] != post.cover_media_id:
        new_cover = require_media(
            db, company_id, values["cover_media_id"], field="cover_media_id"
        )
        changes.append(
            (
                "Cover picture",
                post.cover_media.file_name if post.cover_media else None,
                new_cover.file_name if new_cover else None,
            )
        )
        post.cover_media_id = values["cover_media_id"]

    if "kind" in values and values["kind"] != post.kind:
        changes.append(("Type", KIND_LABELS[post.kind], KIND_LABELS[values["kind"]]))
        post.kind = values["kind"]

    for field, label in _LABELS.items():
        if field in values and values[field] != getattr(post, field):
            changes.append((label, getattr(post, field), values[field]))
            setattr(post, field, values[field])

    if "body" in values and (values["body"] or "") != (post.body or ""):
        if post.status != PostStatus.draft and is_empty_html(values["body"]):
            raise field_error(
                "body", "Text is required for a post that is public or scheduled."
            )
        before, after = len(html_to_text(post.body)), len(html_to_text(values["body"]))
        changes.append(("Text", f"{before} characters", f"{after} characters"))
        post.body = values["body"] or ""

    if not changes:
        return post_out(db, post)

    if post.status == PostStatus.published and post_path(post) != old_path:
        redirects.moved(db, company_id, old_path, post_path(post))
        redirects.taken_back(db, company_id, post_path(post))
    safe_flush(db)
    note(
        db, res_model=RES_MODEL, res_id=post.id, company_id=company_id,
        actor_id=actor_id, body=changes_text(changes),
    )  # fmt: skip
    db.refresh(post)
    return post_out(db, post)


def _ready(post: WebPost) -> None:
    if is_empty_html(post.body):
        raise field_error("body", "Text is required before a post can be published.")


def _fmt(db: Session, company_id: UUID, when: datetime) -> str:
    from core.validators import company_zone

    local = when.astimezone(company_zone(db, company_id))
    return f"{local.day} {local:%b %Y, %H:%M}"


def publish_post(
    db: Session,
    post_id: UUID,
    data: PostPublish,
    *,
    company_id: UUID,
    actor_id: UUID,
) -> PostOut:
    post = get_post(db, post_id, company_id)
    _ready(post)
    if data.publish_at is not None and data.publish_at <= now():
        raise field_error(
            "publish_at",
            "Publish time must be still to come. To publish now, leave the time out.",
        )
    if data.publish_at is not None:
        if post.status == PostStatus.published:
            raise conflict(
                "This post is already public. Take it off the site before "
                "scheduling it for later."
            )
        post.status = PostStatus.scheduled
        post.publish_at = data.publish_at
        body = f"Scheduled to be published on {_fmt(db, company_id, data.publish_at)}."
    else:
        if post.status == PostStatus.published:
            raise conflict("This post is already published.")
        post.status = PostStatus.published
        post.publish_at = None
        post.published_at = now()
        redirects.taken_back(db, company_id, post_path(post))
        body = "Published."
    safe_flush(db)
    note(
        db, res_model=RES_MODEL, res_id=post.id, company_id=company_id,
        actor_id=actor_id, body=body,
    )  # fmt: skip
    db.refresh(post)
    return post_out(db, post)


def unpublish_post(
    db: Session, post_id: UUID, reason: str, *, company_id: UUID, actor_id: UUID
) -> PostOut:
    post = get_post(db, post_id, company_id)
    if post.status == PostStatus.draft:
        raise conflict("This post is a draft already.")
    was = post.status
    post.status = PostStatus.draft
    post.publish_at = None
    safe_flush(db)
    note(
        db, res_model=RES_MODEL, res_id=post.id, company_id=company_id,
        actor_id=actor_id,
        body=(
            f"Taken off the site. Reason: {reason}"
            if was == PostStatus.published
            else f"No longer scheduled. Reason: {reason}"
        ),
    )  # fmt: skip
    db.refresh(post)
    return post_out(db, post)


def publish_due(db: Session) -> int:
    """Publish every scheduled post whose time has come (all companies)."""
    due = (
        db.query(WebPost)
        .filter(WebPost.status == PostStatus.scheduled, WebPost.publish_at <= now())
        .all()
    )
    for post in due:
        post.status = PostStatus.published
        post.published_at = post.publish_at
        post.publish_at = None
        redirects.taken_back(db, post.company_id, post_path(post))
        safe_flush(db)
        note(
            db, res_model=RES_MODEL, res_id=post.id, company_id=post.company_id,
            actor_id=None, body="Published at its scheduled time.",
        )  # fmt: skip
    return len(due)


def delete_post(
    db: Session, post_id: UUID, *, company_id: UUID, can_publish: bool = True
) -> None:
    post = get_post(db, post_id, company_id)
    if post.status == PostStatus.published and not can_publish:
        raise conflict(needs_publish_message("post"))
    body = f"Post deleted: {post.title} ({STATUS_LABELS[post.status]})."
    db.delete(post)
    safe_flush(db)
    site_note(db, company_id, body)


def bulk_delete_posts(
    db: Session, ids: list[UUID], *, company_id: UUID, can_publish: bool = True
) -> BulkDeleteResult:
    rows = (
        db.query(WebPost)
        .filter(WebPost.company_id == company_id, WebPost.id.in_(ids))
        .all()
    )
    gone: list[str] = []
    failed: list[BulkDeleteFailure] = []
    for row in rows:
        if row.status == PostStatus.published and not can_publish:
            failed.append(
                BulkDeleteFailure(
                    id=row.id, label=row.title, reason=needs_publish_message("post")
                )
            )
            continue
        gone.append(row.title)
        db.delete(row)
    if gone:
        safe_flush(db)
        site_note(db, company_id, many_text("Posts deleted", gone))
    else:
        safe_commit(db)
    return BulkDeleteResult(deleted=len(gone), failed=failed)
