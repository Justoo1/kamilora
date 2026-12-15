"""Ready-made content: page layouts, and the starter site.

Nobody should meet an empty page. "Create website" writes a small site
from what the company already told the platform (its name, tagline and
contact details; for a school, its motto and founding year), as drafts for
someone to read, correct and publish. A new page can start from one of the
layouts here too.

Everything written here goes through the same block schemas an editor's
save does, so a layout can never store something the site can't draw.
"""

import secrets
from uuid import UUID

from pydantic import TypeAdapter
from sqlalchemy.orm import Session

from core.db import safe_flush
from core.validators import field_error

from .. import sources
from ..blocks import Block, dump_blocks
from ..models import NavLocation, WebForm, WebNavItem, WebPage, WebSite
from ..schemas import FormIn, PageTemplate
from .common import company_of

_BLOCKS = TypeAdapter(list[Block])


def _id() -> str:
    return secrets.token_urlsafe(9)


def _checked(blocks: list[dict]) -> list[dict]:
    return dump_blocks(_BLOCKS.validate_python([{"id": _id(), **b} for b in blocks]))


# ── Page layouts ──────────────────────────────────────────────────────────────

PAGE_TEMPLATES = (
    PageTemplate(key="blank", name="Blank page", description="Start with nothing."),
    PageTemplate(
        key="landing",
        name="Landing page",
        description="A large heading, three highlights and a call to action.",
    ),
    PageTemplate(
        key="about",
        name="About us",
        description="Who you are: a story, some facts and your team.",
    ),
    PageTemplate(
        key="contact",
        name="Contact",
        description="Your contact details, a map and a form.",
    ),
    PageTemplate(
        key="team",
        name="Our team",
        description="Photos, names and roles of your people.",
    ),
    PageTemplate(
        key="faq",
        name="Questions and answers",
        description="The questions you are asked most, with their answers.",
    ),
    PageTemplate(
        key="gallery",
        name="Gallery",
        description="A page of photographs.",
    ),
)


def _landing(name: str, tagline: str | None) -> list[dict]:
    return [
        {
            "type": "hero",
            "heading": f"Welcome to {name}"[:160],
            "text": tagline or "Say in a sentence or two what makes you different.",
            "layout": "centre",
            "primary": {"label": "Contact us", "href": "/contact"},
        },
        {
            "type": "cards",
            "heading": "What we offer",
            "columns": 3,
            "items": [
                {"title": "First highlight", "text": "Describe it in a sentence."},
                {"title": "Second highlight", "text": "Describe it in a sentence."},
                {"title": "Third highlight", "text": "Describe it in a sentence."},
            ],
        },
        {
            "type": "cta",
            "heading": "Want to know more?",
            "text": "We would be glad to hear from you.",
            "primary": {"label": "Get in touch", "href": "/contact"},
            "section": {"background": "brand"},
        },
    ]


def _about(name: str, facts: dict) -> list[dict]:
    year = facts.get("established_year")
    blocks: list[dict] = [
        {
            "type": "rich_text",
            "html": (
                f"<h2>About {_esc(name)}</h2>"
                "<p>Tell your story here: how you began, what you stand for "
                "and who you serve.</p>"
            ),
        },
        {
            "type": "facts",
            "heading": "At a glance",
            "items": [
                {"value": str(year) if year else "Year", "label": "Founded"},
                {"value": "0", "label": "Change this number"},
                {"value": "0", "label": "Change this number"},
            ],
        },
        {
            "type": "staff",
            "heading": "Our team",
            "items": [
                {"name": "Name", "role": "Role"},
                {"name": "Name", "role": "Role"},
                {"name": "Name", "role": "Role"},
            ],
        },
    ]
    return blocks


def _contact(form_id: UUID | None) -> list[dict]:
    blocks: list[dict] = [
        {
            "type": "contact",
            "heading": "Contact us",
            "text": "We would be glad to hear from you.",
            "show_social": True,
        },
    ]
    if form_id is not None:
        blocks.append(
            {"type": "form", "heading": "Send us a message", "form_id": str(form_id)}
        )
    return blocks


def _team() -> list[dict]:
    return [
        {
            "type": "staff",
            "heading": "Our team",
            "text": "The people who make it happen.",
            "items": [{"name": "Name", "role": "Role"} for _ in range(6)],
        }
    ]


def _faq() -> list[dict]:
    return [
        {
            "type": "faq",
            "heading": "Questions and answers",
            "items": [
                {
                    "question": "Write a question people often ask",
                    "answer_html": "<p>Answer it here.</p>",
                },
                {
                    "question": "Write another question",
                    "answer_html": "<p>Answer it here.</p>",
                },
            ],
        }
    ]


def _gallery() -> list[dict]:
    return [{"type": "gallery", "heading": "Gallery", "columns": 3, "items": []}]


def _esc(text: str) -> str:
    import html

    return html.escape(text)


def _first_form(db: Session, company_id: UUID) -> UUID | None:
    return (
        db.query(WebForm.id)
        .filter(WebForm.company_id == company_id, WebForm.is_active.is_(True))
        .order_by(WebForm.created_at, WebForm.id)
        .limit(1)
        .scalar()
    )


def page_template(db: Session, company_id: UUID, key: str) -> list[dict]:
    """The blocks a new page starts with."""
    if key not in {template.key for template in PAGE_TEMPLATES}:
        raise field_error("template", "Choose one of the layouts offered.")
    company = company_of(db, company_id)
    site = db.query(WebSite).filter(WebSite.company_id == company_id).first()
    name = site.name if site else company.company_name
    tagline = site.tagline if site else company.tagline
    facts = sources.fetch_source(db, company_id, "school.profile") or {}
    builders = {
        "blank": lambda: [],
        "landing": lambda: _landing(name, tagline),
        "about": lambda: _about(name, facts),
        "contact": lambda: _contact(_first_form(db, company_id)),
        "team": _team,
        "faq": _faq,
        "gallery": _gallery,
    }
    return _checked(builders[key]())


# ── The starter site ──────────────────────────────────────────────────────────

CONTACT_FORM = {
    "name": "Contact",
    "fields": [
        {"label": "Your name", "type": "text", "required": True, "key": "name"},
        {"label": "Email", "type": "email", "required": True, "key": "email"},
        {"label": "Phone", "type": "phone", "key": "phone"},
        {"label": "Message", "type": "long_text", "required": True, "key": "message"},
    ],
    "submit_label": "Send message",
    "success_message": "Thank you. We have received your message and will reply soon.",
}

ENQUIRY_FORM = {
    "name": "Admission enquiry",
    "fields": [
        {
            "label": "Parent or guardian's name",
            "type": "text",
            "required": True,
            "key": "guardian_name",
        },
        {"label": "Email", "type": "email", "required": True, "key": "email"},
        {"label": "Phone", "type": "phone", "required": True, "key": "phone"},
        {
            "label": "Child's name",
            "type": "text",
            "required": True,
            "key": "child_name",
        },
        {"label": "Child's date of birth", "type": "date", "key": "date_of_birth"},
        {
            "label": "Class or year you are asking about",
            "type": "text",
            "key": "class_wanted",
        },
        {
            "label": "Anything you would like to ask",
            "type": "long_text",
            "key": "message",
        },
        {
            "label": "I agree to be contacted about this enquiry",
            "type": "consent",
            "key": "consent",
        },
    ],
    "submit_label": "Send enquiry",
    "success_message": (
        "Thank you for your enquiry. Our admissions office will be in touch."
    ),
}


def _add_form(db: Session, company_id: UUID, spec: dict) -> WebForm:
    data = FormIn(**spec)
    form = WebForm(
        company_id=company_id,
        name=data.name,
        fields=[field.model_dump() for field in data.fields],
        submit_label=data.submit_label,
        success_message=data.success_message,
    )
    db.add(form)
    safe_flush(db)
    return form


def _add_page(
    db: Session,
    site: WebSite,
    *,
    title: str,
    slug: str,
    blocks: list[dict],
    actor_id: UUID | None,
    is_home: bool = False,
    description: str | None = None,
) -> WebPage:
    page = WebPage(
        company_id=site.company_id,
        title=title,
        slug=slug,
        is_home=is_home,
        draft_content=_checked(blocks),
        has_unpublished_changes=True,
        seo_description=description,
        updated_by_id=actor_id,
    )
    db.add(page)
    safe_flush(db)
    return page


def seed_starter_site(
    db: Session, site: WebSite, *, actor_id: UUID | None
) -> list[tuple[str, UUID]]:
    """Write the starter pages, forms and menus. Not committed: the caller
    saves it with the site. Everything is a draft. Returns what was made, as
    (chatter model, id), for the caller to note on each record's trail."""
    company_id = site.company_id
    facts = sources.fetch_source(db, company_id, "school.profile") or {}
    is_school = bool(facts)
    offered = {source.key for source in sources.available_sources(db, company_id)}
    tagline = facts.get("motto") or site.tagline
    if facts.get("motto") and not site.tagline:
        site.tagline = facts["motto"][:200]

    contact_form = _add_form(db, company_id, CONTACT_FORM)
    enquiry_form = _add_form(db, company_id, ENQUIRY_FORM) if is_school else None

    home: list[dict] = [
        {
            "type": "hero",
            "heading": f"Welcome to {site.name}"[:160],
            "text": tagline or "Say in a sentence or two what makes you different.",
            "layout": "centre",
            "primary": (
                {"label": "Admissions", "href": "/admissions"}
                if is_school
                else {"label": "Contact us", "href": "/contact"}
            ),
            "secondary": {"label": "About us", "href": "/about"},
        },
        {
            "type": "cards",
            "heading": "Why families choose us" if is_school else "What we offer",
            "columns": 3,
            "items": [
                {"title": "First highlight", "text": "Describe it in a sentence."},
                {"title": "Second highlight", "text": "Describe it in a sentence."},
                {"title": "Third highlight", "text": "Describe it in a sentence."},
            ],
        },
        {"type": "news", "heading": "Latest news", "count": 3},
        {
            "type": "events",
            "heading": "Coming up",
            "count": 4,
            "section": {"background": "tint"},
        },
        {
            "type": "cta",
            "heading": "Come and see us" if is_school else "Want to know more?",
            "text": "We would be glad to hear from you.",
            "primary": {"label": "Get in touch", "href": "/contact"},
            "section": {"background": "brand"},
        },
    ]
    pages: list[tuple[str, WebPage]] = []
    pages.append(
        (
            "Home",
            _add_page(
                db,
                site,
                title="Home",
                slug="home",
                blocks=home,
                actor_id=actor_id,
                is_home=True,
            ),  # fmt: skip
        )
    )
    pages.append(
        (
            "About",
            _add_page(
                db,
                site,
                title="About us",
                slug="about",
                blocks=_about(site.name, facts),
                actor_id=actor_id,
            ),  # fmt: skip
        )
    )
    if is_school:
        admissions: list[dict] = [
            {
                "type": "rich_text",
                "html": (
                    "<h2>Admissions</h2>"
                    "<p>Explain how a family applies: who you admit, when, "
                    "what you ask for and what happens next.</p>"
                ),
            },
        ]
        if "admissions.apply" in offered:
            admissions.append(
                {
                    "type": "source",
                    "source": "admissions.apply",
                    "heading": "Apply online",
                    "section": {"background": "tint"},
                }
            )
        if "school.term_dates" in offered:
            admissions.append(
                {
                    "type": "source",
                    "source": "school.term_dates",
                    "heading": "Term dates",
                }
            )
        admissions.append(
            {
                "type": "form",
                "heading": "Ask us about a place",
                "form_id": str(enquiry_form.id),
            }
        )
        pages.append(
            (
                "Admissions",
                _add_page(
                    db,
                    site,
                    title="Admissions",
                    slug="admissions",
                    blocks=admissions,
                    actor_id=actor_id,
                ),  # fmt: skip
            )
        )
    contact_page = _add_page(
        db, site, title="Contact", slug="contact",
        blocks=_contact(contact_form.id), actor_id=actor_id,
    )  # fmt: skip

    position = 0
    for label, page in pages:
        db.add(
            WebNavItem(
                company_id=company_id,
                location=NavLocation.header,
                label=label,
                page_id=page.id,
                position=position,
            )  # fmt: skip
        )
        position += 1
    for label, url in (("News", "/news"), ("Events", "/events")):
        db.add(
            WebNavItem(
                company_id=company_id,
                location=NavLocation.header,
                label=label,
                url=url,
                position=position,
            )  # fmt: skip
        )
        position += 1
    db.add(
        WebNavItem(
            company_id=company_id,
            location=NavLocation.header,
            label="Contact",
            page_id=contact_page.id,
            position=position,
        )  # fmt: skip
    )
    db.add(
        WebNavItem(
            company_id=company_id,
            location=NavLocation.footer,
            label="Contact",
            page_id=contact_page.id,
            position=0,
        )  # fmt: skip
    )
    safe_flush(db)
    made: list[tuple[str, UUID]] = [("web_pages", page.id) for _, page in pages]
    made.append(("web_pages", contact_page.id))
    made.append(("web_forms", contact_form.id))
    if enquiry_form is not None:
        made.append(("web_forms", enquiry_form.id))
    return made
