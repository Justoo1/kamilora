from uuid import UUID

from sqlalchemy.orm import Session

from core.db import safe_commit

from ..models import WordException

# Built-in acronyms that should always render in upper-case regardless of
# how the caller typed them. Kept tiny on purpose — tenants can override
# casing for other terms via WordException.
BUILTIN_ACRONYMS = frozenset({"SOP", "QA", "QC", "ISO", "GMP", "GLP", "GCP"})


DEFAULT_EXCEPTIONS = (
    "and",
    "the",
    "of",
    "in",
    "on",
    "at",
    "to",
    "for",
    "by",
    "with",
    "a",
    "an",
)


def _seed_defaults_if_empty(db: Session, company_id: UUID) -> None:
    """Lazy-seed the 12 default exception words for a tenant the first time
    the title-case service runs for them. Idempotent — only seeds when the
    tenant has zero rows."""
    existing_count = (
        db.query(WordException).filter(WordException.company_id == company_id).count()
    )
    if existing_count > 0:
        return
    for word in DEFAULT_EXCEPTIONS:
        db.add(WordException(company_id=company_id, word=word))
    safe_commit(db)


def _load_exception_words(db: Session, company_id: UUID) -> set[str]:
    rows = (
        db.query(WordException.word)
        .filter(WordException.company_id == company_id)
        .all()
    )
    return {r[0].lower() for r in rows}


def title_case_for_company(db: Session, name: str, company_id: UUID) -> str:
    """Normalise *name* to project title-case rules for the given tenant.

    Rules:
      - First whitespace-separated token is always capitalised.
      - A token that is all-uppercase AND contains at least one alphabetic
        character is treated as an acronym and kept verbatim.
      - Tokens in the tenant's WordException list (case-insensitive) stay
        lowercase, unless they're the first token.
      - All other tokens become `tok.capitalize()`.

    On the first call for a tenant the 12 default exceptions are seeded.
    """
    _seed_defaults_if_empty(db, company_id)
    exceptions = _load_exception_words(db, company_id)

    tokens = name.split()
    if not tokens:
        return name

    out: list[str] = []
    for idx, tok in enumerate(tokens):
        if tok.isupper() and any(c.isalpha() for c in tok):
            out.append(tok)
            continue
        if tok.upper() in BUILTIN_ACRONYMS:
            out.append(tok.upper())
            continue
        if idx == 0:
            out.append(tok.capitalize())
            continue
        if tok.lower() in exceptions:
            out.append(tok.lower())
        else:
            out.append(tok.capitalize())
    return " ".join(out)
