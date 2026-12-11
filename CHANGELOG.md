# Kamilora — Changelog

All notable changes to Kamilora are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

---

## [Unreleased]

### Chatter — Record Discussion Threads & Automatic Field Tracking

Odoo-`mail`-style infrastructure (EPIC ERP-400, Phase 2, on top of the Synapse chat app). Any business record can opt into a discussion thread with followers, comments/log notes, and **automatic field-change tracking** (e.g. *"Status: active → on_leave"*, authored by the acting user). Notifications reunite with Synapse in the inbox.

**Integration guide for teammates:** [`backend/app/api/v1/chatter/README.md`](backend/app/api/v1/chatter/README.md) — how to make a model Chatter-enabled (2-line opt-in), the HTTP API, the `<Chatter>` widget, gotchas, and a checklist.

#### 1. Backend — new `chatter` module (`backend/app/api/v1/chatter/`)

- **Models** — `chatter_messages` (polymorphic `(res_model, res_id)` with **no FK** to the parent, so threads survive record deletion for audit; `message_type` ∈ `comment` | `note` | `tracking`), `chatter_tracking_values`, `chatter_followers` (unique per `(res_model, res_id, user_id)`), `chatter_notifications`. Migration `28a569c3c529`.
- **`registry.py` + `mixin.py`** — a model opts in with `Chattered` + `__chatter_model__` + `__chatter_track__` (`{column: "Label"}`), then `register_chatter_model(Model, app_name=...)`. Chatter endpoints inherit the parent record's RBAC; unknown `res_model` → 404.
- **`tracking.py`** — `before_flush`/`after_flush` Session listeners auto-post a `tracking` message + per-field old→new rows on any tracked-column change. Acting user resolved from `current_actor_id` (`core/context.py`), set by the new async **`ActorContextMiddleware`** (`core/middlewares.py`) so the ContextVar survives the threadpool dispatch into sync endpoints. Best-effort: never breaks the user's transaction. ORM-only (bulk `.update()` is not tracked); updates only, not creates.
- **`services.py` / `controllers.py` / `permissions.py`** — post/list/delete messages, follow/unfollow, notification fan-out to followers + `mentioned_user_ids`.

#### 2. Synapse inbox merge (additive)

- **`backend/app/api/v1/synapse/`** — `GET /synapse/inbox` now also returns unread `chatter_notifications` (`notifications[]`, included in `total_unread`); new `POST /synapse/inbox/{notification_id}/read`. Chatter notifications publish a `notification` event over the existing per-user Synapse SSE channel — no SSE changes needed.

#### 3. Frontend — drop-in `<Chatter>` widget

- **`frontend/lib/chatter.ts`** — typed client (`getThread`, `postMessage`, `getFollowers`, `addFollower`, `removeFollower`).
- **`frontend/components/shared/Chatter/`** — `Chatter` (followers bar + composer + timeline), `Composer` (comment / internal-note toggle), `MessageItem` (renders `tracking` entries as *"Field: old → new"*). Reuses `components/shared/UserAvatar.tsx`.
- **Demo embed** — an **Activity** card on the Employee detail page (`frontend/app/(dashboard)/hr/employees/[id]/page.tsx`); `Employee` registered with `app_name="hr_employees"`.

#### 4. Tests

- `tests/api/v1/chatter/` — models (follower uniqueness, owned-children cascade, cascade-free polymorphic target), CRUD, permissions, and the keystone **`test_chatter_tracking.py`** (a tracked-field change posts a `tracking` message authored by the acting user with the correct old→new value, plus the inbox merge). 18/18 passing.

---

### Accounting Module — Journal Entry Deep Links, Reversal Reference & List UX

Makes journal entries navigable in both directions (document ↔ entry), shows the original document on reversals, and improves the entries list. The journal-entry response gained transient link fields resolved on the backend.

---

#### 1. Backend — Journal Entry Source/Document Resolution

- **`backend/app/api/v1/accounting/schemas.py`** — `AccountMoveResponse` gained:
  - `source_number: str | None` — for refund moves (credit notes), the number of the original invoice/bill being reversed (via the credit note's `source_invoice_id`).
  - `document_type: str | None` (`invoice` | `bill` | `credit_note` | `payment`) and `document_id: UUID | None` — the source document that generated the entry, for UI deep-linking.
- **`backend/app/api/v1/accounting/services.py`**
  - Added `_attach_move_links(db, moves, company_id)` — batch-resolves, per move: the owning document via `Invoice.move_id` / `Payment.move_id` (sets `document_type`/`document_id`), and for refund credit notes the original document number via `source_invoice_id` (sets `source_number`). Sets all three to `None` by default. Uses a module-level `_INVOICE_DOCUMENT_TYPE` map.
  - `list_journal_entries` and `get_journal_entry` now call `_attach_move_links` before returning.
- **Tests** — `tests/api/v1/accounting/test_credit_notes.py::TestReversalSourceNumber`:
  - Reversal entry exposes `source_number` = original invoice number (even when the user typed a custom ref) and deep-links `document_type=credit_note` / `document_id`.
  - A normal invoice entry has `source_number=None` and links `document_type=invoice` / `document_id`.

#### 2. Frontend — Bidirectional Navigation & List Improvements

- **`frontend/lib/accounting.ts`**
  - `AccountMoveResponse` gained `source_number`, `document_type`, `document_id`.
  - Added `journalEntryDocumentHref(entry)` → builds the detail-page href for the entry's source document (payments fall back to the payments list, which has no dedicated detail page).
- **`journal-entries/page.tsx`**
  - **Reference** column added; for reversal entries it shows the original document number (`source_number`, mono) instead of the free-text ref.
  - Reversal entries (`out_refund` / `in_refund`) render their total as **negative** in destructive color; **"Total Debit"** header renamed to **"Total"**.
  - **Entry #** is now a link to its source document (row click still opens the slide-over; the link `stopPropagation`s).
  - Deep link: `?entry=<moveId>` auto-opens that entry's slide-over.
  - Table body scrolls vertically (`max-h-[60vh]`) with a sticky, opaque header.
- **`components/InvoiceDetailContent.tsx`** — posted invoices/bills show a **Journal Entry → View entry** link (`/accounting/journal-entries?entry=<move_id>`). Also: the **Credit Note** (reverse) action now shows on `posted` **and** `paid` documents (was hidden once fully paid); **Register Payment** stays gated to unpaid/partial.
- **`credit-notes/[id]/page.tsx`** — posted credit notes show the same **Journal Entry → View entry** link.

---

#### Summary

| File | Change |
|---|---|
| `accounting/schemas.py` | `source_number`, `document_type`, `document_id` on `AccountMoveResponse` |
| `accounting/services.py` | `_attach_move_links` resolves owning document + reversal source; wired into list/get journal entries |
| `lib/accounting.ts` | New move link fields + `journalEntryDocumentHref()` |
| `journal-entries/page.tsx` | Reference column, signed reversal totals, "Total" rename, Entry # deep link, `?entry=` auto-open, vertical scroll + sticky header |
| `InvoiceDetailContent.tsx` | View-journal-entry link; Credit Note action on posted **and** paid |
| `credit-notes/[id]/page.tsx` | View-journal-entry link |

---

### Accounting Module — Taxes, Config UI, Permission Gating & Line-Item Tax

Closes the gaps between the accounting backend and frontend: surfaces the previously UI-less Taxes/Tax Groups CRUD, adopts the per-sub-resource permission model across the module, adds account editing, and wires per-line taxes end-to-end through invoice/bill/credit-note creation, editing, and posting.

---

#### 1. Frontend — Taxes & Tax Groups Management UI

- **`frontend/lib/accounting.ts`**
  - Added `Tax*` / `TaxGroup*` types and API functions: `fetchTaxes`, `createTax`, `updateTax`, `deleteTax`, `fetchTaxGroups`, `createTaxGroup`, `updateTaxGroup`, `deleteTaxGroup`.
  - Added `notes` to `AccountResponse`.
- **`frontend/app/(dashboard)/accounting/taxes/page.tsx`** — new page: list + create/edit modal (scope, computation, amount, group, tax/refund accounts, price-include flags, active) + delete with in-use error handling.
- **`frontend/app/(dashboard)/accounting/tax-groups/page.tsx`** — new page: list + create/edit modal (name, sequence) + delete.
- **`frontend/lib/nav-configs.ts`** — added **Taxes** and **Tax Groups** leaves under the Configuration group, with per-leaf `appId` (`taxes`) and existing leaves tagged (`accounts`, `journals`).

#### 2. Frontend — Edit Account

- **`chart-of-accounts/components/EditAccountModal.tsx`** — new modal editing `name` / `notes` / `is_reconcilable` (code & type read-only) via existing `PATCH /accounts/{id}`.
- **`chart-of-accounts/components/AccountTypeSection.tsx`** — added an Edit (pencil) action and gated the activate/deactivate toggle on permission.

#### 3. Frontend — Permission Gating Rollout

- Replaced the ad-hoc redirect guard in **chart-of-accounts** with `<PermissionGate>` + `useAppPermissions`.
- Gated all accounting pages on read and their create/update/delete controls per sub-resource: Chart of Accounts (`accounts`), Journals (`journals`), Taxes/Tax Groups (`taxes`), and the transactional pages — invoices, bills, credit-notes, payments, journal-entries (`accounting`). Applied in the shared `InvoiceListContent` / `InvoiceDetailContent` / `PaymentListContent` and the route pages (UI is defense-in-depth; backend remains source of truth).

#### 4. Backend — Per-Line Taxes on Documents

- **`backend/app/api/v1/accounting/schemas.py`**
  - Added `tax_ids: list[UUID] = Field(default_factory=list)` to `InvoiceLineCreate` (reused by invoices, bills, credit-notes, and updates). The service (`_build_invoice_lines`) already validated IDs, attached `line.taxes`, and computed `price_tax` / `price_total` — Pydantic was silently dropping the field.
- **`backend/app/api/v1/accounting/services.py`** — fixed posting to actually post tax lines (previously debited AR/credited AP for the tax-inclusive total but only credited/debited the pre-tax `subtotal`, leaving the entry unbalanced when a line had tax):
  - `post_invoice`, `post_bill`, `post_credit_note` now split each line via the existing `_line_tax_breakdown` helper into its net base + a journal line per tax with a configured account (credit notes use the tax's *refund* account). Taxes without an account fold into the line base. Balances for price-exclusive taxes.

#### 5. Frontend — Tax Selection in Line Items

- **`invoices/new/components/InvoiceLineEditor.tsx`**
  - Replaced the Tax-column stub with a per-line multi-select rendered in a **portal** (fixed-positioned) so it is not clipped by the line-items table's `overflow-x-auto`.
  - `LineItem.tax_stub` → `tax_ids: string[]`.
  - Added `computeLineAmounts()` — a client-side port of the backend Odoo-14 tax engine (price-inclusive back-out, sequence ordering, `include_base_amount` chaining) for live line/total previews.
- **`invoices/new/components/InvoiceTotalsPanel.tsx`** — Tax row computed from selected taxes (was hardcoded `0`).
- Wired taxes through all entry points — **invoices/new**, **bills/new**, **credit-notes/new**, and the edit modes in **InvoiceDetailContent** and **credit-notes/[id]**: loads active taxes scoped by document kind (customer → `sale`, vendor → `purchase`), prefills from saved lines, sends `tax_ids` on create/update, and clears selections when a credit note flips customer↔vendor.
- Read-only detail views now show a **Tax** row in the totals (`amount_total − amount_untaxed`).
- **`frontend/lib/accounting.ts`** — `tax_ids` on `InvoiceLineCreate`; `price_tax` / `price_total` / `tax_ids` on the `InvoiceLine` response.

---

#### Summary

| File | Change |
|---|---|
| `accounting/schemas.py` | `tax_ids` on `InvoiceLineCreate` |
| `accounting/services.py` | `post_invoice` / `post_bill` / `post_credit_note` post per-tax journal lines via `_line_tax_breakdown` |
| `lib/accounting.ts` | Tax/TaxGroup types + CRUD; `tax_ids` / `price_tax` / `price_total` on line types; `notes` on account |
| `taxes/page.tsx`, `tax-groups/page.tsx` | New config CRUD pages |
| `chart-of-accounts/*` | Edit Account modal + permission-gated controls |
| `InvoiceLineEditor.tsx` | Portal-based tax multi-select + client-side tax compute |
| `InvoiceTotalsPanel.tsx` | Real tax total |
| invoices/bills/credit-notes (new + detail/edit) | Load/scope taxes, prefill, send `tax_ids` |
| `nav-configs.ts` | Taxes / Tax Groups nav + per-leaf `appId` |

**Known limitation:** posting balances for price-exclusive taxes; `_line_tax_breakdown` computes tax on the gross subtotal, so price-inclusive taxes may not balance (pre-existing, not addressed here).

**Tests:** added `test_posting_with_tax_balances_and_credits_tax_account` (DR AR gross / CR Revenue net / CR Tax account) — full accounting suite 123 passing.

---

### Partners Module — Tag Management (ERP-320)

Closes the last identified gap from the partners frontend audit: tags were read-only in the UI. Backend now exposes dedicated tag endpoints and accepts `tag_ids` on create/update; the form gains a full tag selector with inline creation.

---

#### 1. Backend — New Tag Endpoints

- **`backend/app/api/v1/partners/controllers.py`**
  - Added `GET /partners/tags` → `list_tags_endpoint` — returns all tags for the current tenant, ordered by name. Requires `partners_viewer` or above.
  - Added `POST /partners/tags` → `create_tag_endpoint` — creates a new tag scoped to the current tenant. Returns `HTTP 409` if the name already exists within the tenant. Requires `partners_editor` or above.
  - Both routes are registered before `GET /{partner_id}` so the literal path `/tags` is matched first.

- **`backend/app/api/v1/partners/schemas.py`**
  - Added `TagCreate` schema: `name: str (1–64 chars)`, `color: str | None (max 20 chars)`.
  - Added `tag_ids: list[UUID] = []` to `PartnerCreate`.
  - Added `tag_ids: list[UUID] | None = None` to `PartnerUpdate` — `None` (field absent) leaves existing tags untouched; an empty list `[]` clears all tags.

- **`backend/app/api/v1/partners/services.py`**
  - Added `list_tags(db, *, company_id)` — queries `PartnerTag` filtered and ordered by name.
  - Added `create_tag(db, data, *, company_id)` — checks uniqueness, creates and commits the tag.
  - Added `_resolve_tags(db, tag_ids, company_id)` — private helper; fetches `PartnerTag` rows by ID list, enforcing tenant scope.
  - Updated `create_partner()` — excludes `tag_ids` from the `model_dump()` payload before constructing the `Partner` instance; calls `db.flush()` then sets `partner.tags` via the resolved tags list.
  - Updated `update_partner()` — pops `tag_ids` from the `exclude_unset` payload before the field-set loop; if the key was present, syncs `partner.tags` with the resolved list.

---

#### 2. Frontend — Tag Selector UI

- **`frontend/lib/partners.ts`**
  - Added `TagCreate` interface: `{ name: string; color?: string | null }`.
  - Added `tag_ids?: string[]` to both `PartnerCreate` and `PartnerUpdate` interfaces.
  - Added `getTags()` — `GET /partners/tags`.
  - Added `createTag(data)` — `POST /partners/tags`.

- **`frontend/app/(dashboard)/partners/components/PartnerFormContent.tsx`**
  - Added `TagSelector` component (self-contained in-file):
    - Loads all tenant tags on mount.
    - Renders selected tags as color-aware removable chips.
    - Search input filters unselected tags in a floating dropdown.
    - If the typed name has no exact match, shows a **Create "…"** row with an 8-color preset palette picker.
    - On create, refreshes the tag list and handles `409` gracefully by matching the existing tag instead.
    - Uses `mousedown` (not `click`) on dropdown items to prevent the input's `onBlur` from closing the list before selection registers.
    - Click-outside via `useRef` + `document.addEventListener("mousedown", …)`.
  - Added `selectedTags: TagSummary[]` form state — initialised from `existing?.tags ?? []` in edit mode.
  - Added `<TagSelector>` to the **General Information** section, spanning both grid columns.
  - `handleSubmit` now includes `tag_ids: selectedTags.map((t) => t.id)` in the request payload.

---

#### Summary

| File | Change |
|---|---|
| `partners/schemas.py` | `TagCreate` schema; `tag_ids` on `PartnerCreate` / `PartnerUpdate` |
| `partners/services.py` | `list_tags`, `create_tag`, `_resolve_tags`; tag sync in `create_partner` / `update_partner` |
| `partners/controllers.py` | `GET /partners/tags`, `POST /partners/tags` endpoints |
| `frontend/lib/partners.ts` | `TagCreate` type; `tag_ids` on interfaces; `getTags()`, `createTag()` |
| `PartnerFormContent.tsx` | `TagSelector` component; `selectedTags` state; `tag_ids` in submit payload |

---

### Pending
- Auth epic (AUTH-1 → AUTH-18) — see `docs/auth-jira-tasks.md`
- Frontend company settings page API wiring (deferred until auth validated on staging)
- R2 env vars to be added to `.env` and `.env.staging`

---

## [0.4.0] — 2026-05-15

### Accounting Module — Backend Fixes (ERP-313 → ERP-318 follow-up)

Three backend changes were made to resolve data integrity and API correctness issues discovered during an accounting frontend audit.

---

#### 1. Invoice Line Discount Field (P0 — Data Integrity Bug)

**Problem:** `InvoiceLineEditor` on the frontend showed a `Disc %` column and computed the correct discounted total locally. However, the backend `InvoiceLineCreate` schema had no `discount` field, so the submitted payload always carried the raw `price_unit`. The backend stored `subtotal = quantity × price_unit` (full price) while the UI displayed a discounted amount — the two were silently out of sync.

**Changes:**

- **`backend/app/api/v1/accounting/models.py`**
  - Added `discount = Column(Numeric(5, 2), nullable=False, default=0)` to the `InvoiceLine` model, placed directly above the existing `subtotal` column.

- **`backend/app/api/v1/accounting/schemas.py`**
  - Added `discount: Decimal = Field(default=Decimal("0"), ge=0, le=100, decimal_places=2)` to `InvoiceLineCreate`.
  - Added `discount: Decimal` to `InvoiceLineResponse` so discount is returned in API responses.

- **`backend/app/api/v1/accounting/services.py`**
  - Updated `_build_invoice_lines()` to compute `subtotal = quantity × price_unit × (1 - discount/100)` using `Decimal.quantize(ROUND_DOWN)` for precision. The `discount` value is now persisted to the `InvoiceLine` row.

- **`backend/app/alembic/versions/f1a2b3c4d5e6_add_discount_to_invoice_lines.py`** *(new migration)*
  - Adds `discount NUMERIC(5,2) NOT NULL DEFAULT 0` to the `invoice_lines` table.
  - `down_revision = "18d5d07f6dc6"` (chained after the chart-of-accounts `is_active` migration to keep a single linear Alembic head).
  - `downgrade()` drops the column.

---

#### 2. Bills List — Date Range Filtering (P1 — Silent API Gap)

**Problem:** `GET /accounting/bills` only accepted `status` and `partner_id` query parameters. The frontend `getBillsFiltered()` always sent `date_from` and `date_to`, but these were silently ignored — date filtering was broken for bills. The invoices endpoint already supported date filtering correctly.

**Changes:**

- **`backend/app/api/v1/accounting/controllers.py`** — `list_bills_endpoint`
  - Added `date_from: date | None = Query(default=None)` and `date_to: date | None = Query(default=None)` query parameters, mirroring the pattern already used by `list_invoices_endpoint` (line 218–219).
  - Both values are passed through to `list_bills()`.

- **`backend/app/api/v1/accounting/services.py`** — `list_bills()`
  - Added `date_from: date | None = None` and `date_to: date | None = None` keyword arguments.
  - Delegates to `list_invoices()` with these values forwarded — no filtering logic was duplicated since `list_invoices` already handles both conditions.

---

#### 3. Credit Notes List — Date Range Filtering (P1 — Silent API Gap)

**Problem:** Identical to the bills gap above. `GET /accounting/credit-notes` accepted only `status`, `partner_id`, and `invoice_type`. The frontend `getCreditNotes()` always sent `date_from` / `date_to`, which were silently ignored — date filtering on the credit notes list was broken.

**Changes:**

- **`backend/app/api/v1/accounting/controllers.py`** — `list_credit_notes_endpoint`
  - Added `date_from: date | None = Query(default=None)` and `date_to: date | None = Query(default=None)`, mirroring `list_invoices_endpoint` / `list_bills_endpoint`. Both are passed through to `list_credit_notes()`.

- **`backend/app/api/v1/accounting/services.py`** — `list_credit_notes()`
  - Added `date_from` / `date_to` keyword arguments and the corresponding `Invoice.date >= / <= ` filters (same form as `list_invoices()`).

---

#### 4. Rich-Text Line Descriptions (Feature — Odoo parity)

**Problem:** Accountants migrating from Odoo rely on rich text (tables, lists, styling) in invoice/bill/credit-note **Notes** and line-item **Descriptions**. `invoices.note` was already `TEXT`, but `invoice_lines.description` was `VARCHAR(255)` — too small to hold formatted HTML with tables.

**Changes:**

- **`backend/app/api/v1/accounting/models.py`** — `InvoiceLine.description` changed from `String(255)` to `Text` (now holds sanitized HTML, matching `invoices.note`).
- **`backend/app/api/v1/accounting/schemas.py`** — `InvoiceLineCreate.description` cap raised from `max_length=255` to `max_length=50_000` (bounded to keep payloads sane; the frontend sanitizes on input and on render).
- **`backend/app/alembic/versions/0a6d6811897e_widen_invoice_line_description_to_text.py`** *(new migration)* — `ALTER COLUMN invoice_lines.description TYPE TEXT`. `down_revision = "f1a2b3c4d5e6"` (single linear head). Downgrade narrows back to `VARCHAR(255)` (may truncate).
- Frontend: stored HTML is sanitized with DOMPurify on render (XSS-safe); the editor is TipTap (StarterKit + tables).

---

#### Summary

| File | Change |
|---|---|
| `models.py` | `InvoiceLine.discount` column added; `InvoiceLine.description` → `Text` |
| `schemas.py` | `discount` in `InvoiceLineCreate`/`InvoiceLineResponse`; `description` cap 255 → 50 000 |
| `services.py` | Discount applied in subtotal; `list_bills()` and `list_credit_notes()` accept date range |
| `controllers.py` | `list_bills_endpoint` and `list_credit_notes_endpoint` accept `date_from` / `date_to` |
| `f1a2b3c4d5e6_add_discount_to_invoice_lines.py` | Migration — adds `discount` column |
| `0a6d6811897e_widen_invoice_line_description_to_text.py` | Migration — `invoice_lines.description` → `TEXT` |

---

## [0.3.0] — 2026-03-23

### Company Settings & Multi-Tenant Architecture (COMPANY-1 → COMPANY-6)

#### Architecture
- **Restructured `core/model.py`** — split single `BaseModel` into two abstract base classes:
  - `CoreModel` — `id` + timestamps only. Used by `Company` (avoids self-referential FK).
  - `BaseModel(CoreModel)` — inherits CoreModel and adds `company_id (UUID, FK → companies.id, nullable, indexed, ondelete=SET NULL)`. Every model that inherits `BaseModel` gets `company_id` automatically with no extra code.
- Removed `TenantModel` — no longer needed; `BaseModel` is now the universal tenant base.
- Every platform record (`User`, `UserProfile`, `UserGroup`, `SecurityGroup`, `RefreshToken`) is now automatically scoped to a company.

#### New Module — `api/v1/company/`
- `Company` model (`CoreModel`) — fields: identity (name, tagline, website, email, phone, fax), address (line1, city, state, postal_code, country), financial (currency, fiscal year, tax ID, registration), branding (logo URL, favicon URL, primary/secondary/accent colors).
- Singleton `get_or_create` service — always returns the first company record, auto-creating a default (`Kamilora`, `#ef5425`, `USD`, `United States`) if none exists.
- PATCH semantics: `None` values from `Form(None)` defaults are filtered before model construction so unset fields never overwrite existing DB values.

#### API Endpoints — `GET|PATCH|DELETE /company/`
| Method | Path | Auth |
|---|---|---|
| GET | `/company/` | Any authenticated user |
| PATCH | `/company/update` | Admin only |
| DELETE | `/company/logo` | Admin only |
| DELETE | `/company/favicon` | Admin only |

#### Auth — `require_admin` dependency
- Added `require_admin` to `auth/dependencies.py` — reusable FastAPI dependency that checks `user.is_admin=True`.
- Used for all company write endpoints. Available for any future admin-only route.
- Avoids creating duplicate security groups (no `company/permissions.py`).

#### Cloudflare R2 File Storage
- Logo and favicon uploads go to Cloudflare R2 (S3-compatible) via `boto3`.
- `company/utils.py` — `save_company_file(file, subdir)` uploads and returns public URL; `delete_company_file(url)` best-effort deletes.
- Allowed types: `image/png`, `image/jpeg`, `image/svg+xml`. Others return HTTP 400.
- Model stores public URL, not a file path.
- New config constants in `core/config.py`: `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME`, `R2_PUBLIC_URL`.
- `boto3==1.38.0` + `botocore==1.38.0` added to `requirements.txt`.

#### Database Migrations
- `1d38d97507fc` — Creates `companies` table; seeds default company record using `gen_random_uuid()`.
- `883a85e88c89` — Adds `company_id` to all existing tables (`users`, `user_profiles`, `user_groups`, `security_groups`, `refresh_tokens`); backfills 321 users, 321 user_profiles, 11 security_groups, 177 refresh_tokens.

#### Tests
- 14 new tests in `tests/test_company.py`. R2 calls mocked via `unittest.mock.patch`.
- Full suite: **72/72 passing at 80% coverage**.

---

## [0.2.0] — 2026-03-18

### Auth System Audit (AUTH epic — in progress)

- Completed full audit of authentication and authorization system — see `docs/auth-system-audit.md`.
- Identified 18 tasks across 4 sprints — see `docs/auth-jira-tasks.md`.
- Critical bugs documented (Sprint 1, AUTH-1 → AUTH-5): shared OTP state, missing admin onboarding flow, token revocation gaps, rate limiting absent, account lockout missing.

---

## [0.1.0] — Initial Build

### Infrastructure
- FastAPI backend with SQLAlchemy 2.0, Alembic, PostgreSQL.
- Module auto-discovery via `core/module_loader.py` — walks `api.v1.*` for `controllers.py` with a `router` attribute and registers at `/{module_name}`.
- Permission auto-sync via `core/permissions.py` — discovers `permissions.py` in each module and syncs security groups on startup.
- Docker Compose stack: FastAPI + PostgreSQL + Nginx + Celery/Beat.
- Nginx: Docker DNS resolver config to prevent 502 after container restarts; backend `/docs` and `/redoc` exposed through reverse proxy.

### Auth Module (`api/v1/auth/`)
- JWT access + refresh token flow.
- Two-factor authentication (2FA) via OTP email.
- Security groups + user groups for role-based access control.
- `get_current_user`, `require_permission` dependencies in `auth/dependencies.py`.

### Users Module (`api/v1/users/`)
- `User` model with `is_admin` flag, `UserProfile`, `UserGroup`.
- Admin-managed user creation flow.

### Deployment
- Makefile helpers: `make deploy`, `make migrate`, `make logs`, `make test` and git workflow targets.
- Staging server documented in `docs/staging-server.md`.
- Nginx restart (not reload) on deploy to pick up upstream changes cleanly.
