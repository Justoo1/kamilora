"""Central AI exposure policy for the auto-catalog tier (Tier 0).

Owned by the ai_assistant module, NOT by the business modules: a module can
make itself LESS reachable through Tier 1 hints (``AI_HINTS`` /
``openapi_extra={"x-ai": ...}``), never more than this file allows. There is
deliberately no hint key that widens access — "hints cannot loosen" holds by
construction, not by a runtime comparison someone could get wrong.

The default for any module not listed is ``READ_WRITE`` — read, plus writes
that always pause into an approval card. Auto writes are additionally gated by
``AUTO_WRITES_ENABLED`` so they roll out one module at a time (Phase 4).

Tier 2 (a module's own ``ai_tools.py`` tools, ``ai_entity`` descriptors and
``AI_APP_SEARCH``) is not governed here: those are reviewed code with their
own permissions, and they always take precedence over the auto path.
"""

from enum import IntEnum


class Access(IntEnum):
    """Ordered so ``min()`` is "the stricter of two"."""

    DENY = 0
    READ = 1
    READ_WRITE = 2  # writes always go through AIPendingAction approval


class DataClass(IntEnum):
    """Ordered so ``max()`` is "the stricter of two"."""

    GENERAL = 0
    # Person data. The routes already redact personal fields for callers
    # without the owning app's ``seepersonaldata`` verb (hr/controllers.py);
    # calling them in-process inherits that. The auto tier additionally never
    # WRITES person data — that stays with reviewed Tier 2 tools.
    PERSONAL = 1
    # Regulated (GLP/GxP) records: read-only on the auto tier, always.
    GXP = 2


DEFAULT_ACCESS = Access.READ_WRITE

MODULE_ACCESS: dict[str, Access] = {
    # ── Never visible (V2 plan §A3) ──────────────────────────────────────────
    "synapse": Access.DENY,  # private communications
    "chatter": Access.DENY,  # private communications
    "voice_calls": Access.DENY,  # Synapse calls: who called whom; never placed by the model
    "users": Access.DENY,  # admin surface
    "security_groups": Access.DENY,  # admin surface
    "user_profiles": Access.DENY,  # raw personal profiles
    # Not in §A3 but the same reasoning: session/credential endpoints, the
    # tenant's own configuration, and the assistant's own conversations and
    # pending actions — an auto-exposed ai_assistant would let the model
    # approve its own proposals.
    "auth": Access.DENY,
    "company": Access.DENY,
    "ai_assistant": Access.DENY,
    # ── Read-only ────────────────────────────────────────────────────────────
    "qadm": Access.READ,
    "deviation_tracker": Access.READ,
    "chem_inventory": Access.READ,  # chain of custody stays human-only (§A3)
    "substance_tracker": Access.READ,  # chain of custody stays human-only (§A3)
    "study_radar": Access.READ,  # V2 plan §A3: "studies, milestones — read-only"
    # Clinical records on GLP study animals (SOAP notes, treatments, endpoint
    # scores): regulated, signed, read-only on the auto tier like the others.
    "veterinary": Access.READ,
    # Gap-free document numbering counters: a write here would break every
    # module's numbering, so the auto tier can only look.
    "sequences": Access.READ,
    # Controlled quality documents with an access log on every download:
    # filing, versions and trash stay with people.
    "document_library": Access.READ,
    # What a company says in public, and what strangers wrote to it: the
    # assistant can look things up, people write and publish.
    "website": Access.READ,
    # Who is offered a place is a person's decision, and a family is written
    # to on each one: the assistant can look applications up, not move them.
    "admissions": Access.READ,
    # Invitations email families and switching an account off locks a family
    # out: people do those. The assistant can look accounts and
    # announcements up.
    "portal": Access.READ,
    # Only a gateway's webhook and the development sandbox's payment page:
    # nothing for the assistant. Staff see online payments under Fees.
    "online_payments": Access.DENY,
}

MODULE_DATA_CLASS: dict[str, DataClass] = {
    "qadm": DataClass.GXP,
    "deviation_tracker": DataClass.GXP,
    "chem_inventory": DataClass.GXP,
    "substance_tracker": DataClass.GXP,
    "study_radar": DataClass.GXP,
    "veterinary": DataClass.GXP,
    "document_library": DataClass.GXP,
    "hr": DataClass.PERSONAL,
    # Students are mostly minors: dates of birth, guardians, medical notes.
    "school": DataClass.PERSONAL,
    # Who was absent, late or excused, and why: minors' personal data.
    "attendance": DataClass.PERSONAL,
    # Marks, grades, positions and teachers' comments on minors.
    "exams": DataClass.PERSONAL,
    # What each family owes and paid, discounts given, reminders sent.
    "fees": DataClass.PERSONAL,
    # Salaries, tax and SSNIT numbers, bank and mobile money accounts.
    "payroll": DataClass.PERSONAL,
    # Messages visitors sent: names, emails, phone numbers, what they asked.
    "website": DataClass.PERSONAL,
    # Children applying, their guardians' contacts, medical notes, documents.
    "admissions": DataClass.PERSONAL,
    # Families' sign-ins, their children and what the school told them.
    "portal": DataClass.PERSONAL,
    # Who paid what online, their email and name as the gateway gave them.
    "online_payments": DataClass.PERSONAL,
}

# Modules whose auto create/update operations are switched on, one at a time;
# a module absent here is effectively READ on the auto tier whatever
# MODULE_ACCESS says. Every write still pauses into an approval card.
# partners first (2026-10-10): non-regulated, flat schemas, and its update
# route applies only the fields sent (model_dump(exclude_unset=True)).
AUTO_WRITES_ENABLED: frozenset[str] = frozenset({"partners"})

# Hard cap on rows returned by any auto list/search, whatever the endpoint
# itself allows.
MAX_AUTO_LIMIT = 50


def module_access(module: str) -> Access:
    return MODULE_ACCESS.get(module, DEFAULT_ACCESS)


def module_data_class(module: str) -> DataClass:
    return MODULE_DATA_CLASS.get(module, DataClass.GENERAL)


def effective_access(
    module: str,
    *,
    hint_read_only: bool = False,
    data_class: DataClass = DataClass.GENERAL,
) -> Access:
    """The stricter of policy, hints and data class — never looser than policy."""
    access = module_access(module)
    if hint_read_only or data_class >= DataClass.PERSONAL:
        access = min(access, Access.READ)
    if access is Access.READ_WRITE and module not in AUTO_WRITES_ENABLED:
        access = Access.READ
    return access
