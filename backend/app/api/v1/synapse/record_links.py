"""ERP record cards in chat (ADR 0001 D9 + its 2026-11-06 amendment).

A message that names a record — a pasted Kamilora link, or a typed sequence number
such as ``QDEV-2026-0042`` / ``PO00042`` / ``VET00007`` — gets a reference row
(``MessageRecordRef``). The card is never copied into the message: it's looked
up for each viewer when shown, through the record's own Chatter permissions
(``read_actions`` on its app, then ``visible_to``), so a person who can't open
the record sees "Restricted record" and nothing of its content.

No other module is edited to make this work:
- typed numbers come from the sequences module (``SEQUENCE_DEFAULTS`` — each
  sequence code's prefix) plus Chatter's registry (the record type and the
  ``title_field`` that holds its number);
- pasted links match ``ROUTES`` below, which is strings only — no imports.
"""

import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.chatter.registry import ChatterModelMeta, get_chatter_meta
from api.v1.users.models import User
from core.cache import get_user_groups_cache, set_user_groups_cache

from .schemas import RecordCard, RecordRef

logger = logging.getLogger(__name__)

MAX_REFS_PER_MESSAGE = 10

# res_model (Chatter key) → the record's screen. ``{id}`` is the record UUID.
ROUTES: dict[str, str] = {
    "qadm_audit": "/qadm/audits/{id}",
    "qadm_finding": "/qadm/findings/{id}",
    "qadm_capa": "/qadm/capas/{id}",
    "qadm_deviation": "/qadm/deviations/{id}",
    "qadm_report_production": "/qadm/document-formats/{id}",
    "dvt_deviation": "/deviation_tracker/deviations/{id}",
    "dvt_capa": "/deviation_tracker/capas/{id}",
    "sr_study": "/study-radar/studies/{id}",
    "veterinary_case": "/veterinary/cases/{id}",
    "sop_documents": "/sop-tracker/documents/{id}",
    "sop_reading_groups": "/sop-tracker/reading-groups/{id}",
    "purchase.order": "/purchase/orders/{id}",
    "sale_orders": "/sales/{id}",
    "partners": "/partners/{id}",
    "employees": "/hr/employees/{id}",
    "support_tickets": "/support/tickets/{id}",
    "maintenance_equipment": "/maintenance/equipment/{id}",
    "maintenance_request": "/maintenance/requests/{id}",
    "st_substance": "/substance-tracker/substances/{id}",
    "chem_chemical": "/chem-inventory/chemicals/{id}",
    "cost_estimate": "/pt-costing/cost-estimates/{id}",
    "so.item_request": "/supply/requests/{id}",
    "consultants": "/consultant-management/{id}",
    "crm_opportunities": "/crm/opportunities/{id}",
    "facility.reservation": "/facility/reservations/{id}",
    "env_alarm_event": "/environmental/alarms/{id}",
    "env_device": "/environmental/devices/{id}",
    "product.template": "/products/{id}",
}

# Sequence code → Chatter key, where they differ. Every other numbered
# sequence code already IS its record's Chatter key (qadm_capa, sr_study, …).
SEQUENCE_RES_MODEL: dict[str, str] = {
    "vet_case": "veterinary_case",
    "qadm_ncr": "qadm_deviation",  # NCRs are deviations of type NCR
    "dvt_ncr": "dvt_deviation",
    "po": "purchase.order",
    "so": "sale_orders",
    "est": "cost_estimate",
    "item_request": "so.item_request",
    "tsys": "tms.test_system",
}

_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


@dataclass(frozen=True)
class _NumberRule:
    prefix: str
    res_model: str
    pattern: re.Pattern


@lru_cache(maxsize=1)
def _route_patterns() -> list[tuple[str, re.Pattern]]:
    out = []
    for res_model, template in ROUTES.items():
        path = re.escape(template).replace(re.escape("{id}"), f"({_UUID})")
        # A bare path or a full URL on any host; the id must end the segment.
        out.append((res_model, re.compile(rf"(?:https?://[^\s/]+)?{path}(?![\w-])")))
    return out


@lru_cache(maxsize=1)
def _number_rules() -> list[_NumberRule]:
    from api.v1.sequences.seed import SEQUENCE_DEFAULTS

    rules = []
    for code, (prefix, *_rest) in SEQUENCE_DEFAULTS.items():
        stable = prefix.split("%(", 1)[0]
        if len(stable) < 2:  # empty or one-letter prefixes would match ordinary words
            continue
        res_model = SEQUENCE_RES_MODEL.get(code, code)
        meta = get_chatter_meta(res_model)
        if meta is None or not hasattr(meta.model, meta.title_field):
            continue
        rules.append(
            _NumberRule(
                prefix=stable,
                res_model=res_model,
                # Case-sensitive (numbers are upper case) and anchored so "po" or
                # "SOP" inside a word never matches. The tail is the number.
                pattern=re.compile(
                    rf"(?<![\w/-]){re.escape(stable)}[0-9][0-9A-Za-z/-]*"
                ),
            )
        )
    # Longest prefix first: "QCAPA-" must win over a shorter "CAPA-".
    return sorted(rules, key=lambda r: len(r.prefix), reverse=True)


def extract_refs(
    db: Session, *, company_id: UUID, body: str | None
) -> list[tuple[str, UUID]]:
    """Records a message names, in order, de-duplicated, at most 10. Only
    records that exist in the company are kept."""
    if not body:
        return []
    found: list[tuple[str, UUID]] = []
    seen: set[tuple[str, UUID]] = set()

    def add(res_model: str, res_id: UUID) -> None:
        key = (res_model, res_id)
        if key not in seen and len(found) < MAX_REFS_PER_MESSAGE:
            seen.add(key)
            found.append(key)

    for res_model, pattern in _route_patterns():
        meta = get_chatter_meta(res_model)
        if meta is None:
            continue
        for match in pattern.finditer(body):
            res_id = UUID(match.group(1))
            record = db.get(meta.model, res_id)
            if record is not None and getattr(record, "company_id", None) == company_id:
                add(res_model, res_id)

    claimed: list[tuple[int, int]] = []  # spans already matched by a longer prefix
    for rule in _number_rules():
        meta = get_chatter_meta(rule.res_model)
        if meta is None:
            continue
        for match in rule.pattern.finditer(body):
            if any(s <= match.start() < e for s, e in claimed):
                continue
            token = match.group(0).rstrip("-/")
            claimed.append((match.start(), match.end()))
            column = getattr(meta.model, meta.title_field)
            record = (
                db.query(meta.model.id)
                .filter(column == token, meta.model.company_id == company_id)
                .first()
            )
            if record is not None:
                add(rule.res_model, record.id)
    return found


# ── Per-viewer access (the read half of auth.dependencies._check_app_access) ──


class ViewerAccess:
    """What one viewer may read, worked out once per request rather than once
    per card. Mirrors ``auth.dependencies._check_app_access`` (same group
    cache, admins bypass) plus Chatter's two gates: a ``read_actions`` verb on
    the record's app (or an ``also_apps`` app), then ``visible_to``."""

    def __init__(self, db: Session, user_id: UUID):
        self.db = db
        self.user_id = user_id
        user = db.get(User, user_id)
        self.is_admin = bool(user and user.is_admin)
        groups = get_user_groups_cache(user_id)
        if groups is None and user is not None:
            groups = [
                {"app_name": g.app_name, "permissions": g.permissions}
                for g in user.groups
            ]
            set_user_groups_cache(user_id, groups)
        self.perms: dict[str, set[str]] = {}
        for g in groups or []:
            self.perms.setdefault(g["app_name"], set()).update(
                p for p in (g["permissions"] or "").split(",") if p
            )

    def has(self, app_name: str, action: str) -> bool:
        return self.is_admin or action in self.perms.get(app_name, set())

    def can_read(self, meta: ChatterModelMeta, res_id: UUID) -> bool:
        if not self.is_admin and not any(
            self.has(app, action)
            for app in (meta.app_name, *meta.also_apps)
            for action in meta.read_actions
        ):
            return False
        if meta.visible_to is not None:
            try:
                return bool(meta.visible_to(self.db, res_id, self.user_id))
            except Exception:  # a broken rule must fail closed, never open
                logger.exception("visible_to failed for %s %s", meta.res_model, res_id)
                return False
        return True


def _status_label(record) -> str | None:
    for attr in ("state", "status"):
        value = getattr(record, attr, None)
        if value is None:
            continue
        raw = getattr(value, "value", value)  # enum → its value
        if isinstance(raw, str) and raw:
            # A label, not a code (CB-17): "in_progress" → "In progress".
            return raw.replace("_", " ").replace(".", " ").strip().capitalize()
    return None


def _subtitle(record, meta: ChatterModelMeta) -> str | None:
    for attr in ("title", "name", "subject", "description"):
        if attr == meta.title_field:
            continue
        value = getattr(record, attr, None)
        if isinstance(value, str) and value.strip():
            text = value.strip()
            return text if len(text) <= 120 else text[:119] + "…"
    return None


def resolve_cards(
    db: Session, *, company_id: UUID, user_id: UUID, refs: list[RecordRef]
) -> list[RecordCard]:
    """Cards for ``refs`` as THIS viewer may see them."""
    access = ViewerAccess(db, user_id)
    cards: list[RecordCard] = []
    for ref in refs:
        meta = get_chatter_meta(ref.res_model)
        base = {"res_model": ref.res_model, "res_id": ref.res_id}
        if meta is None:
            cards.append(RecordCard(**base, found=False))
            continue
        record = db.get(meta.model, ref.res_id)
        if record is None or getattr(record, "company_id", None) != company_id:
            cards.append(RecordCard(**base, label=meta.label, found=False))
            continue
        if not access.can_read(meta, ref.res_id):
            cards.append(RecordCard(**base, found=True, accessible=False))
            continue
        title = getattr(record, meta.title_field, None)
        template = ROUTES.get(ref.res_model)
        cards.append(
            RecordCard(
                **base,
                found=True,
                accessible=True,
                label=meta.label,
                title=str(title) if title is not None else meta.label,
                subtitle=_subtitle(record, meta),
                status=_status_label(record),
                href=template.format(id=ref.res_id) if template else None,
            )
        )
    return cards


def can_read_record(
    db: Session, *, user_id: UUID, company_id: UUID, res_model: str, res_id: UUID
) -> bool:
    meta = get_chatter_meta(res_model)
    if meta is None:
        return False
    record = db.get(meta.model, res_id)
    if record is None or getattr(record, "company_id", None) != company_id:
        return False
    return ViewerAccess(db, user_id).can_read(meta, res_id)


# ── Who in a chat could not open a shared record ──────────────────────────────

MAX_NAMED = 5


def members_without_access(
    db: Session,
    *,
    channel_id: UUID,
    company_id: UUID,
    res_model: str,
    res_id: UUID,
    exclude_user_id: UUID,
) -> list[User]:
    """The chat's members, other than ``exclude_user_id`` (the sharer), who
    would see "Restricted record" on this record's card. A deactivated account
    can't sign in to see anything, so it never blocks a share."""
    from sqlalchemy.orm import joinedload

    from .models import ChannelMember

    meta = get_chatter_meta(res_model)
    if meta is None:
        return []
    members = (
        db.query(User)
        .join(ChannelMember, ChannelMember.user_id == User.id)
        .options(joinedload(User.profile))
        .filter(
            ChannelMember.channel_id == channel_id,
            ChannelMember.company_id == company_id,
            User.id != exclude_user_id,
            User.active.is_(True),
        )
        .all()
    )
    return [u for u in members if not ViewerAccess(db, u.id).can_read(meta, res_id)]


def _name(user: User) -> str:
    profile = getattr(user, "profile", None)
    return (profile.full_name if profile and profile.full_name else None) or user.email


def share_blocked_message(blocked: list[User], *, is_dm: bool) -> str | None:
    """Why the record can't go into this chat, or None when everyone can open
    it. A direct message names the person; a group says to share with the
    people who have access one by one instead."""
    if not blocked:
        return None
    names = sorted(_name(u) for u in blocked)
    if is_dm:
        return (
            f"{names[0]} doesn't have access to this record, so they couldn't "
            "open it. Share it with someone who does."
        )
    shown = names[:MAX_NAMED]
    rest = len(names) - len(shown)
    listed = ", ".join(shown) + (f" and {rest} more" if rest else "")
    who = "1 person" if len(names) == 1 else f"{len(names)} people"
    verb = "doesn't" if len(names) == 1 else "don't"
    return (
        f"{who} in this chat {verb} have access to this record: {listed}. "
        "Share it directly with the people who do instead."
    )
