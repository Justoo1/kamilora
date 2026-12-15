"""Website API, mounted at /api/v1/website.

Two halves. Everything under ``/public`` is the public site's: no sign-in,
the company found from the request's hostname, published content only,
and the two routes that write (a form submission, a visit count) are rate
limited per network address. Everything else is the builder, behind the
``website`` permissions.

Static paths (``/pages/options``, ``/pages/bulk-delete``) are declared
before the ``/{id}`` routes they share a prefix with.
"""

from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status

from api.v1.auth.dependencies import (
    CurrentUser,
    check_permission_now,
    require_permission,
)
from core.dependencies import CurrentCompany, DbSession
from core.middlewares import limiter
from core.utils import get_client_ip

from . import sources
from .models import MediaKind, NavLocation, PostKind, PostStatus, SubmissionStatus
from .schemas import (
    BulkDeleteResult,
    BulkIds,
    BulkStatus,
    BulkStatusResult,
    Dashboard,
    DomainCreate,
    DomainOut,
    EventIn,
    EventListItem,
    EventOut,
    EventUpdate,
    FormIn,
    FormListItem,
    FormOut,
    FormUpdate,
    MediaItem,
    MediaUpdate,
    NavOut,
    NavSave,
    PageContent,
    PageCreate,
    PageListItem,
    PageOut,
    PageTemplate,
    PageUpdate,
    PageVersionItem,
    PageVersionOut,
    PostIn,
    PostListItem,
    PostOut,
    PostPublish,
    PostUpdate,
    PublicEvent,
    PublicEventList,
    PublicPost,
    PublicPostPage,
    PublicResolve,
    PublicSite,
    PublicSitemap,
    PublicSubmit,
    PublicSubmitResult,
    PublicView,
    PublishSite,
    Reason,
    RedirectIn,
    RedirectOut,
    SiteCreate,
    SiteOut,
    SiteState,
    SiteUpdate,
    SubmissionListItem,
    SubmissionOut,
    SubmissionUpdate,
)
from .services import events as event_services
from .services import forms as form_services
from .services import media as media_services
from .services import pages as page_services
from .services import posts as post_services
from .services import public as public_services
from .services import redirects as redirect_services
from .services import site as site_services
from .services.starter import PAGE_TEMPLATES

APP = "website"

router = APIRouter()

can_read = Depends(require_permission(APP, ["read"]))
can_create = Depends(require_permission(APP, ["create"]))
can_update = Depends(require_permission(APP, ["update"]))
can_delete = Depends(require_permission(APP, ["delete"]))
can_publish = Depends(require_permission(APP, ["publish"]))
can_configure = Depends(require_permission(APP, ["configure"]))

NO_CONTENT = status.HTTP_204_NO_CONTENT


def _has(db, current_user, request: Request, verb: str) -> bool:
    """Whether the caller holds ``verb``, for a route whose answer depends
    on it instead of being refused without it."""
    try:
        check_permission_now(db, current_user, request, APP, [verb])
    except HTTPException:
        return False
    return True


# ══ The public site ═══════════════════════════════════════════════════════════


# A rate-limited route takes ``response``: the limiter writes its headers
# there, and without it a route that returns plain data fails once the
# limiter is on (it is off in tests; tests/core/test_public_rate_limits.py
# runs these with it on).


def _host(request: Request) -> str | None:
    """The site hostname the visitor asked for. The site's own server and
    the front door pass it as ``X-Site-Host``; a direct call has only Host.
    Trusting the header gives nothing away: every site here is public."""
    return request.headers.get("x-site-host") or request.headers.get("host")


@router.get("/public/ping")
@limiter.limit("60/minute")
def public_ping(request: Request, response: Response, db: DbSession):
    return public_services.ping(db, _host(request))


@router.get("/public/site", response_model=PublicSite)
def public_site(request: Request, db: DbSession):
    site = public_services.site_for_host(db, _host(request), allow_maintenance=True)
    return public_services.public_site(db, site)


@router.get("/public/resolve", response_model=PublicResolve)
def public_resolve(
    request: Request, db: DbSession, path: str = Query("/", max_length=300)
):
    site = public_services.site_for_host(db, _host(request))
    return public_services.resolve(db, site.company_id, path)


@router.get("/public/posts", response_model=PublicPostPage)
def public_posts(
    request: Request,
    db: DbSession,
    page: int = Query(1, ge=1, le=10_000),
    kind: str | None = Query(None, max_length=20),
):
    site = public_services.site_for_host(db, _host(request))
    return public_services.posts_page(db, site.company_id, kind=kind, page=page)


@router.get("/public/posts/{slug}", response_model=PublicPost)
def public_post(request: Request, db: DbSession, slug: str):
    site = public_services.site_for_host(db, _host(request))
    return public_services.get_post(db, site.company_id, slug[:120])


@router.get("/public/events", response_model=PublicEventList)
def public_events(request: Request, db: DbSession):
    site = public_services.site_for_host(db, _host(request))
    return public_services.events_list(db, site.company_id)


@router.get("/public/events/{slug}", response_model=PublicEvent)
def public_event(request: Request, db: DbSession, slug: str):
    site = public_services.site_for_host(db, _host(request))
    return public_services.get_event(db, site.company_id, slug[:120])


@router.get("/public/sitemap", response_model=PublicSitemap)
def public_sitemap(request: Request, db: DbSession):
    site = public_services.site_for_host(db, _host(request))
    return public_services.sitemap(db, site)


@router.post("/public/forms/{form_id}/submit", response_model=PublicSubmitResult)
@limiter.limit("6/minute;40/day")
def public_submit(
    request: Request,
    response: Response,
    db: DbSession,
    form_id: UUID,
    data: PublicSubmit,
):
    site = public_services.site_for_host(db, _host(request))
    # The form must be this site's: an id from another company is not found.
    form = form_services.get_form(db, form_id, site.company_id)
    message = form_services.submit(
        db,
        form,
        data,
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    return PublicSubmitResult(message=message)


@router.post("/public/view", status_code=NO_CONTENT)
@limiter.limit("120/minute")
def public_view(request: Request, response: Response, db: DbSession, data: PublicView):
    """Count a visit. Anything that does not look like a person opening a
    real page of a live site is ignored without saying so."""
    try:
        site = public_services.site_for_host(db, _host(request))
    except HTTPException:
        return Response(status_code=NO_CONTENT)
    if not site_services.looks_like_a_bot(request.headers.get("user-agent")):
        path = public_services.is_known_path(db, site.company_id, data.path)
        if path is not None:
            site_services.record_view(db, site.company_id, path)
    return Response(status_code=NO_CONTENT)


# ══ The builder ═══════════════════════════════════════════════════════════════

# ── Site ──────────────────────────────────────────────────────────────────────


@router.get("/site", response_model=SiteState, dependencies=[can_read])
def get_site(db: DbSession, company_id: CurrentCompany):
    return site_services.site_state(db, company_id)


@router.post(
    "/site",
    response_model=SiteOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_site(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: SiteCreate,
):
    return site_services.create_site(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.patch("/site", response_model=SiteOut, dependencies=[can_configure])
def update_site(db: DbSession, company_id: CurrentCompany, data: SiteUpdate):
    return site_services.update_site(db, data, company_id=company_id)


@router.post("/site/publish", response_model=SiteOut, dependencies=[can_publish])
def publish_site(db: DbSession, company_id: CurrentCompany, data: PublishSite):
    return site_services.set_published(db, data.is_published, company_id=company_id)


@router.get("/dashboard", response_model=Dashboard, dependencies=[can_read])
def get_dashboard(db: DbSession, company_id: CurrentCompany):
    return site_services.dashboard(db, company_id)


@router.get("/preview", dependencies=[can_read])
def get_preview(db: DbSession, company_id: CurrentCompany):
    return public_services.preview_data(db, company_id)


@router.get("/sources", dependencies=[can_read])
def list_sources(db: DbSession, company_id: CurrentCompany):
    return [
        {"key": s.key, "label": s.label, "description": s.description}
        for s in sources.available_sources(db, company_id)
    ]


# ── Addresses ─────────────────────────────────────────────────────────────────


@router.get("/domains", response_model=list[DomainOut], dependencies=[can_read])
def list_domains(db: DbSession, company_id: CurrentCompany):
    return site_services.list_domains(db, company_id)


@router.post(
    "/domains",
    response_model=DomainOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def add_domain(db: DbSession, company_id: CurrentCompany, data: DomainCreate):
    return site_services.add_domain(db, data, company_id=company_id)


@router.post(
    "/domains/{domain_id}/primary",
    response_model=list[DomainOut],
    dependencies=[can_configure],
)
def make_domain_primary(db: DbSession, company_id: CurrentCompany, domain_id: UUID):
    return site_services.make_primary(db, domain_id, company_id=company_id)


@router.post(
    "/domains/{domain_id}/check", response_model=DomainOut, dependencies=[can_configure]
)
def check_domain(db: DbSession, company_id: CurrentCompany, domain_id: UUID):
    return site_services.check_domain(db, domain_id, company_id=company_id)


@router.delete(
    "/domains/{domain_id}", response_model=list[DomainOut], dependencies=[can_configure]
)
def delete_domain(db: DbSession, company_id: CurrentCompany, domain_id: UUID):
    return site_services.delete_domain(db, domain_id, company_id=company_id)


# ── Menus ─────────────────────────────────────────────────────────────────────


@router.get("/nav", response_model=NavOut, dependencies=[can_read])
def get_nav(db: DbSession, company_id: CurrentCompany):
    return site_services.get_nav(db, company_id)


@router.put("/nav/{location}", response_model=NavOut, dependencies=[can_update])
def save_nav(
    db: DbSession, company_id: CurrentCompany, location: NavLocation, data: NavSave
):
    return site_services.save_nav(db, location, data, company_id=company_id)


# ── Redirects ─────────────────────────────────────────────────────────────────


@router.get("/redirects", response_model=Page[RedirectOut], dependencies=[can_read])
def list_redirects(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    sort: str | None = Query(None),
):
    query = redirect_services.redirects_query(db, company_id=company_id, q=q, sort=sort)
    return paginate_query(
        db, query, transformer=lambda rows: [redirect_services.to_out(r) for r in rows]
    )


@router.post(
    "/redirects",
    response_model=RedirectOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_redirect(db: DbSession, company_id: CurrentCompany, data: RedirectIn):
    return redirect_services.create_redirect(db, data, company_id=company_id)


@router.post(
    "/redirects/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=[can_configure],
)
def bulk_delete_redirects(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return redirect_services.bulk_delete_redirects(db, data.ids, company_id=company_id)


@router.put(
    "/redirects/{redirect_id}", response_model=RedirectOut, dependencies=[can_configure]
)
def update_redirect(
    db: DbSession, company_id: CurrentCompany, redirect_id: UUID, data: RedirectIn
):
    return redirect_services.update_redirect(
        db, redirect_id, data, company_id=company_id
    )


@router.delete(
    "/redirects/{redirect_id}", status_code=NO_CONTENT, dependencies=[can_configure]
)
def delete_redirect(db: DbSession, company_id: CurrentCompany, redirect_id: UUID):
    redirect_services.delete_redirect(db, redirect_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Media ─────────────────────────────────────────────────────────────────────


@router.get("/media", response_model=Page[MediaItem], dependencies=[can_read])
def list_media(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    kind: MediaKind | None = None,
    missing_alt: bool = False,
    sort: str | None = Query(None),
):
    query = media_services.media_query(
        db, company_id=company_id, q=q, kind=kind, missing_alt=missing_alt, sort=sort
    )
    return paginate_query(
        db, query, transformer=lambda rows: media_services.decorate(db, rows)
    )


@router.post(
    "/media",
    response_model=MediaItem,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def upload_media(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    file: UploadFile = File(...),
    alt_text: str | None = Form(None, max_length=300),
):
    return media_services.upload(
        db,
        file,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
        alt_text=alt_text,
    )


@router.post(
    "/media/bulk-delete", response_model=BulkDeleteResult, dependencies=[can_delete]
)
def bulk_delete_media(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return media_services.bulk_delete_media(db, data.ids, company_id=company_id)


@router.get("/media/{media_id}", response_model=MediaItem, dependencies=[can_read])
def get_media(db: DbSession, company_id: CurrentCompany, media_id: UUID):
    return media_services.to_item(
        db, media_services.get_media(db, media_id, company_id)
    )


@router.patch("/media/{media_id}", response_model=MediaItem, dependencies=[can_update])
def update_media(
    db: DbSession, company_id: CurrentCompany, media_id: UUID, data: MediaUpdate
):
    return media_services.update_media(db, media_id, data, company_id=company_id)


@router.delete("/media/{media_id}", status_code=NO_CONTENT, dependencies=[can_delete])
def delete_media(db: DbSession, company_id: CurrentCompany, media_id: UUID):
    media_services.delete_media(db, media_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Pages ─────────────────────────────────────────────────────────────────────


@router.get("/pages", response_model=Page[PageListItem], dependencies=[can_read])
def list_pages(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    status: str | None = Query(None, max_length=20),
    sort: str | None = Query(None),
):
    query = page_services.pages_query(
        db, company_id=company_id, q=q, status=status, sort=sort
    )
    return paginate_query(db, query, transformer=page_services.decorate)


@router.get("/pages/options", dependencies=[can_read])
def page_options(db: DbSession, company_id: CurrentCompany):
    return page_services.page_options(db, company_id)


@router.get(
    "/pages/templates", response_model=list[PageTemplate], dependencies=[can_read]
)
def page_templates():
    return list(PAGE_TEMPLATES)


@router.post(
    "/pages",
    response_model=PageOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def create_page(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: PageCreate,
):
    return page_services.create_page(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/pages/bulk-delete", response_model=BulkDeleteResult, dependencies=[can_delete]
)
def bulk_delete_pages(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    data: BulkIds,
):
    return page_services.bulk_delete_pages(
        db,
        data.ids,
        company_id=company_id,
        can_publish=_has(db, current_user, request, "publish"),
    )


@router.get("/pages/{page_id}", response_model=PageOut, dependencies=[can_read])
def get_page(db: DbSession, company_id: CurrentCompany, page_id: UUID):
    return page_services.page_out(db, page_services.get_page(db, page_id, company_id))


@router.patch("/pages/{page_id}", response_model=PageOut, dependencies=[can_update])
def update_page(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    page_id: UUID,
    data: PageUpdate,
):
    # Changing a public page's address, or which page is home, changes the
    # public site at once: that is publishing, not editing.
    page = page_services.get_page(db, page_id, company_id)
    sent = data.model_dump(exclude_unset=True)
    moves = ("slug" in sent and sent["slug"] != page.slug) or (
        "is_home" in sent and sent["is_home"] != page.is_home
    )
    if moves and page_services.is_public(page):
        check_permission_now(db, current_user, request, APP, ["publish"])
    return page_services.update_page(
        db, page_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.put(
    "/pages/{page_id}/content", response_model=PageOut, dependencies=[can_update]
)
def save_page_content(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    page_id: UUID,
    data: PageContent,
):
    return page_services.save_content(
        db, page_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/pages/{page_id}/publish", response_model=PageOut, dependencies=[can_publish]
)
def publish_page(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, page_id: UUID
):
    return page_services.publish_page(
        db, page_id, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/pages/{page_id}/unpublish", response_model=PageOut, dependencies=[can_publish]
)
def unpublish_page(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    page_id: UUID,
    data: Reason,
):
    return page_services.unpublish_page(
        db, page_id, data.reason, company_id=company_id,
        actor_id=current_user.get_uuid(),
    )  # fmt: skip


@router.post(
    "/pages/{page_id}/discard", response_model=PageOut, dependencies=[can_update]
)
def discard_page_draft(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, page_id: UUID
):
    return page_services.discard_draft(
        db, page_id, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get(
    "/pages/{page_id}/versions",
    response_model=list[PageVersionItem],
    dependencies=[can_read],
)
def list_page_versions(db: DbSession, company_id: CurrentCompany, page_id: UUID):
    return page_services.list_versions(db, page_id, company_id)


@router.get(
    "/pages/{page_id}/versions/{version_id}",
    response_model=PageVersionOut,
    dependencies=[can_read],
)
def get_page_version(
    db: DbSession, company_id: CurrentCompany, page_id: UUID, version_id: UUID
):
    return page_services.get_version(db, page_id, version_id, company_id)


@router.post(
    "/pages/{page_id}/versions/{version_id}/restore",
    response_model=PageOut,
    dependencies=[can_update],
)
def restore_page_version(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    page_id: UUID,
    version_id: UUID,
):
    return page_services.restore_version(
        db, page_id, version_id, company_id=company_id,
        actor_id=current_user.get_uuid(),
    )  # fmt: skip


@router.delete("/pages/{page_id}", status_code=NO_CONTENT, dependencies=[can_delete])
def delete_page(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    page_id: UUID,
):
    page_services.delete_page(
        db,
        page_id,
        company_id=company_id,
        can_publish=_has(db, current_user, request, "publish"),
    )
    return Response(status_code=NO_CONTENT)


# ── Posts ─────────────────────────────────────────────────────────────────────


@router.get("/posts", response_model=Page[PostListItem], dependencies=[can_read])
def list_posts(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    status: PostStatus | None = None,
    kind: PostKind | None = None,
    sort: str | None = Query(None),
):
    query = post_services.posts_query(
        db, company_id=company_id, q=q, status=status, kind=kind, sort=sort
    )
    return paginate_query(db, query, transformer=post_services.decorate)


@router.post(
    "/posts",
    response_model=PostOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def create_post(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, data: PostIn
):
    return post_services.create_post(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/posts/bulk-delete", response_model=BulkDeleteResult, dependencies=[can_delete]
)
def bulk_delete_posts(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    data: BulkIds,
):
    return post_services.bulk_delete_posts(
        db,
        data.ids,
        company_id=company_id,
        can_publish=_has(db, current_user, request, "publish"),
    )


@router.get("/posts/{post_id}", response_model=PostOut, dependencies=[can_read])
def get_post(db: DbSession, company_id: CurrentCompany, post_id: UUID):
    return post_services.post_out(db, post_services.get_post(db, post_id, company_id))


@router.patch("/posts/{post_id}", response_model=PostOut, dependencies=[can_update])
def update_post(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    post_id: UUID,
    data: PostUpdate,
):
    # A post that is public or scheduled is changed by someone who may
    # publish: an edit to it goes straight to the public.
    post = post_services.get_post(db, post_id, company_id)
    if post.status != PostStatus.draft:
        check_permission_now(db, current_user, request, APP, ["publish"])
    return post_services.update_post(
        db, post_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/posts/{post_id}/publish", response_model=PostOut, dependencies=[can_publish]
)
def publish_post(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    post_id: UUID,
    data: PostPublish,
):
    return post_services.publish_post(
        db, post_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/posts/{post_id}/unpublish", response_model=PostOut, dependencies=[can_publish]
)
def unpublish_post(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    post_id: UUID,
    data: Reason,
):
    return post_services.unpublish_post(
        db, post_id, data.reason, company_id=company_id,
        actor_id=current_user.get_uuid(),
    )  # fmt: skip


@router.delete("/posts/{post_id}", status_code=NO_CONTENT, dependencies=[can_delete])
def delete_post(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    post_id: UUID,
):
    post_services.delete_post(
        db,
        post_id,
        company_id=company_id,
        can_publish=_has(db, current_user, request, "publish"),
    )
    return Response(status_code=NO_CONTENT)


# ── Events ────────────────────────────────────────────────────────────────────


@router.get("/events", response_model=Page[EventListItem], dependencies=[can_read])
def list_events(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    when: str | None = Query(None, max_length=20),
    published: bool | None = None,
    sort: str | None = Query(None),
):
    query = event_services.events_query(
        db, company_id=company_id, q=q, when=when, published=published, sort=sort
    )
    return paginate_query(
        db, query, transformer=lambda rows: event_services.decorate(db, rows)
    )


@router.post(
    "/events",
    response_model=EventOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def create_event(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    data: EventIn,
):
    return event_services.create_event(
        db,
        data,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
        can_publish=_has(db, current_user, request, "publish"),
    )


@router.post(
    "/events/bulk-delete", response_model=BulkDeleteResult, dependencies=[can_delete]
)
def bulk_delete_events(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    data: BulkIds,
):
    return event_services.bulk_delete_events(
        db,
        data.ids,
        company_id=company_id,
        can_publish=_has(db, current_user, request, "publish"),
    )


@router.get("/events/{event_id}", response_model=EventOut, dependencies=[can_read])
def get_event(db: DbSession, company_id: CurrentCompany, event_id: UUID):
    return event_services.event_out(
        db, event_services.get_event(db, event_id, company_id)
    )


@router.patch("/events/{event_id}", response_model=EventOut, dependencies=[can_update])
def update_event(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    event_id: UUID,
    data: EventUpdate,
):
    can = _has(db, current_user, request, "publish")
    event = event_services.get_event(db, event_id, company_id)
    if event.is_published and not can:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This event is public. Only a manager can change it.",
        )
    return event_services.update_event(
        db,
        event_id,
        data,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
        can_publish=can,
    )


@router.delete("/events/{event_id}", status_code=NO_CONTENT, dependencies=[can_delete])
def delete_event(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    event_id: UUID,
):
    event_services.delete_event(
        db,
        event_id,
        company_id=company_id,
        can_publish=_has(db, current_user, request, "publish"),
    )
    return Response(status_code=NO_CONTENT)


# ── Forms ─────────────────────────────────────────────────────────────────────


@router.get("/forms", response_model=Page[FormListItem], dependencies=[can_read])
def list_forms(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    active: bool | None = None,
    sort: str | None = Query(None),
):
    query = form_services.forms_query(
        db, company_id=company_id, q=q, active=active, sort=sort
    )
    return paginate_query(
        db, query, transformer=lambda rows: form_services.decorate(db, rows)
    )


@router.get("/forms/options", dependencies=[can_read])
def form_options(db: DbSession, company_id: CurrentCompany):
    return form_services.form_options(db, company_id)


@router.post(
    "/forms",
    response_model=FormOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def create_form(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, data: FormIn
):
    return form_services.create_form(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/forms/bulk-delete", response_model=BulkDeleteResult, dependencies=[can_delete]
)
def bulk_delete_forms(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return form_services.bulk_delete_forms(db, data.ids, company_id=company_id)


@router.get("/forms/{form_id}", response_model=FormOut, dependencies=[can_read])
def get_form(db: DbSession, company_id: CurrentCompany, form_id: UUID):
    return form_services.form_out(db, form_services.get_form(db, form_id, company_id))


@router.get("/forms/{form_id}/export", dependencies=[can_read])
def export_form_submissions(db: DbSession, company_id: CurrentCompany, form_id: UUID):
    return form_services.export_rows(db, company_id=company_id, form_id=form_id)


@router.patch("/forms/{form_id}", response_model=FormOut, dependencies=[can_update])
def update_form(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    form_id: UUID,
    data: FormUpdate,
):
    return form_services.update_form(
        db, form_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.delete("/forms/{form_id}", status_code=NO_CONTENT, dependencies=[can_delete])
def delete_form(db: DbSession, company_id: CurrentCompany, form_id: UUID):
    form_services.delete_form(db, form_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── What visitors sent ────────────────────────────────────────────────────────


@router.get(
    "/submissions", response_model=Page[SubmissionListItem], dependencies=[can_read]
)
def list_submissions(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    form_id: UUID | None = None,
    status: SubmissionStatus | None = None,
    box: str | None = Query(None, max_length=20),
    sort: str | None = Query(None),
):
    query = form_services.submissions_query(
        db, company_id=company_id, q=q, form_id=form_id, status=status, box=box,
        sort=sort,
    )  # fmt: skip
    return paginate_query(db, query, transformer=form_services.decorate_submissions)


@router.post(
    "/submissions/bulk-status",
    response_model=BulkStatusResult,
    dependencies=[can_update],
)
def bulk_status_submissions(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: BulkStatus,
):
    return form_services.bulk_status(
        db, data.ids, data.status, company_id=company_id,
        actor_id=current_user.get_uuid(),
    )  # fmt: skip


@router.post(
    "/submissions/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=[can_delete],
)
def bulk_delete_submissions(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return form_services.bulk_delete_submissions(db, data.ids, company_id=company_id)


@router.get(
    "/submissions/{submission_id}",
    response_model=SubmissionOut,
    dependencies=[can_read],
)
def get_submission(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    request: Request,
    submission_id: UUID,
):
    return form_services.open_submission(
        db,
        submission_id,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
        can_update=_has(db, current_user, request, "update"),
    )


@router.patch(
    "/submissions/{submission_id}",
    response_model=SubmissionOut,
    dependencies=[can_update],
)
def update_submission(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    submission_id: UUID,
    data: SubmissionUpdate,
):
    return form_services.update_submission(
        db, submission_id, data, company_id=company_id,
        actor_id=current_user.get_uuid(),
    )  # fmt: skip


@router.delete(
    "/submissions/{submission_id}", status_code=NO_CONTENT, dependencies=[can_delete]
)
def delete_submission(db: DbSession, company_id: CurrentCompany, submission_id: UUID):
    form_services.delete_submission(db, submission_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)
