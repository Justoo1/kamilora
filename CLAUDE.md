# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Product and naming

The product is **Kamilora** (Swahili *kamili*, "complete"), an Odoo-style platform. Technical names use `kamilora` (compose projects and containers `kamilora-*`, database `kamilora_db`, cookies `kamilora_*`, nginx `kamilora.conf.template`); nothing in the code, infra or docs refers to the product it was copied from.

- **The product name is a setting, never a literal.** Backend: `config.APP_NAME` (env `APP_NAME`, default "Kamilora") in emails, messages and titles. Frontend: `PRODUCT_NAME` from `lib/product.ts` (env `NEXT_PUBLIC_APP_NAME`). Never write "Kamilora" in user-visible text.
- **Display names differ from code names.** Study Radar is shown as **Projects** and SOP Tracker as **Procedures**. Their packages (`study_radar`, `sop_tracker`), routes (`/study-radar`, `/sop-tracker`), table prefixes (`sr_`, `sop_`), launcher ids and permission app names stay as they are: renaming those means migrations for nothing a user sees.
- Security group names are database identifiers (synced from `permissions.py` by name): renaming one needs a data migration, not just an edit.

## Commands

All developer tasks go through `make`. Services run in Docker Compose — always prefix backend/frontend commands with the Docker exec alias.

### Daily dev

```bash
make dev              # Start all services (frontend :3100, backend :8100, postgres :5532, redis, rabbitmq, celery; host ports set in infra/docker-compose.dev.yml)
make dev-build        # Rebuild images first
make dev-watch        # Keep running beside `make dev`: copies frontend edits into the container
make dev-down         # Stop all
make dev-restart      # Down + up
make dev-logs         # Tail all logs
make be-logs / fe-logs / worker-logs
make be-shell / fe-shell / db-shell    # Bash into container
```

The frontend source is not bind-mounted: on Docker Desktop for Windows the dev server never saw edits on a bind mount, so the page never reloaded. The dev image carries the source and `make dev-watch` (`docker compose watch`) copies each saved file in, rebuilding the image when `package.json` or the lockfile changes. Without it running, the container keeps serving the source it started with. `make lint-fix-frontend` therefore runs ESLint on the host; `make fe-fresh` rebuilds the image and empties Turbopack's cache.

### Lint, format, typecheck

```bash
make lint             # Ruff (backend) + ESLint (frontend)
make lint-fix         # Auto-fix both
make lint-backend / lint-frontend
make lint-fix-backend / lint-fix-frontend
make format           # Ruff format (backend only)
make typecheck        # Pyright (backend) + tsc (frontend)
make typecheck-backend / typecheck-frontend
```

### Tests

```bash
make test             # pytest + Jest
make test-be          # Backend only
make test-fe          # Frontend only
```

Test speed rules (enforced by `tests/core/test_suite_guards.py`): an extra client is `tests.helpers.clients.fresh_client(app)`, never `with TestClient(app)` (that re-runs the app lifespan, and fastapi-pagination then rebuilds the whole OpenAPI schema, ~25 s on CI each time); a route-exists check uses `tests.helpers.routes.route_paths(client.app)`, not `/openapi.json` (`tests/core/test_openapi.py` is the one test that builds it); test users come from `tests.helpers.users.create_verified_user` (one commit, same rows as a sign-up).

### Migrations

```bash
make migrate                          # alembic upgrade head
make migrate-create m="description"   # Generate new revision (autogenerate)
make migrate-history                  # Show history
make migrate-downgrade                # Rollback one step
make check-heads                      # Fail if multiple alembic heads
```

Files under `backend/scripts/` are ignored by `.gitignore` (`backend/scripts/*`) — `git add -f` one that should be tracked.

### Admin utilities

```bash
make gen-secret                        # Generate SECRET_KEY
make gen-fernet-key                    # Generate ENCRYPTION_KEY (valid Fernet)
make make-admin email=u@example.com    # Grant admin + assign company
make activate-user email=u@example.com # Verify email, activate account
```

---

## Architecture overview

### Multi-tenancy

Every entity table inherits from `BaseModel` (`backend/app/core/model.py`), which adds `company_id` (FK → `companies.id`). The `get_current_company()` FastAPI dependency (in `core/dependencies.py`) enforces this scope on every request. The `Company` model itself inherits from `CoreModel` (no `company_id`).

```
CoreModel  ─── id, created_at, updated_at
BaseModel  ─── CoreModel + company_id       ← every business entity
Company    ─── CoreModel only               ← tenant root
```

### Backend module system (`backend/app/api/v1/`)

Each subdirectory is a self-contained feature module:

```
<module>/
  __init__.py        # Optional: ENABLED_REGIONS = {"ke"} to gate by region
  models.py          # SQLAlchemy ORM models (inherit BaseModel)
  schemas.py         # Pydantic v2 request/response schemas
  services.py        # Business logic (db queries, mutations)
  controllers.py     # FastAPI router (variable must be named `router`)
  permissions.py     # APP_PERMISSIONS dict — synced to DB at startup
  reports.py         # (accounting only) Report-specific query logic
```

`core/module_loader.py` scans `api/v1/*` for `controllers.py` files and auto-mounts each `router` at `/api/v1/<module_name>`. No central routing file to update when adding a module.

Current modules: `accounting`, `admissions`, `app_guides`, `attachments`, `attendance`, `auth`, `calendar`, `chatter`, `chem_inventory`, `company`, `consultant_management`, `deviation_tracker`, `document_library`, `document_management`, `exams`, `facility`, `fees`, `hr`, `inventory`, `maintenance`, `partners`, `payroll`, `products`, `pt_costing`, `purchase`, `qadm`, `sales`, `school`, `security_groups`, `sequences`, `sop_tracker`, `study_radar`, `substance_tracker`, `supply_ordering`, `support`, `synapse`, `test_management`, `user_profiles`, `users`, `veterinary`, `voice_calls`, `website`.

`attachments` is a generic "attach a file to any record" feature, modeled on Odoo's `ir_attachment`: an `Attachment` row is addressed by `(res_model, res_id)` with no database foreign key (same polymorphic-target pattern Chatter's own tables use), and every permission check is delegated to the target record's own RBAC rather than keeping one of its own. It depends one-way on `chatter` — it reuses Chatter's existing `res_model` registry (`chatter.registry.CHATTER_MODELS`/`get_chatter_meta`) to resolve "which app's permissions govern this record" instead of inventing a second registry, and posts an audit note via `chatter.services.post_message` on every upload/delete — so any record that already has a Chatter thread is automatically attachment-capable with zero extra registration. Listing/downloading need one of the target's own `read_actions`; uploading needs `create` and deleting needs `delete` on that same app. Nothing in `chatter` imports from `attachments`. This does not replace the handful of modules with their own narrower, FK'd attachment table for a more specific need (SOP Tracker's `SopVersionAttachment`, Study Radar's `StudyAttachment`, Synapse's `MessageAttachment`) — those are unchanged; `attachments` is for every other record that never had a way to attach a file at all.

A Chatter entry written by a change the user approved in the AI Assistant carries `chatter_messages.via = "ai_assistant"` (still authored by that user; the panel shows "via AI Assistant"). It comes from `core/context.py::current_actor_via`, set by the actor middleware for the assistant's in-process route calls and by its executor on the approval path, so a module's own Chatter writes need nothing extra. The assistant tells a user plainly which areas they have no access to (`ai_assistant/access.py`) and knows the page they ask from (`ai_assistant/page_context.py`; a frontend route whose first segment is not its module name goes in `FRONTEND_ROUTE_MODULES` there). Its daily digest (`ai_assistant/digest.py`) counts registers through their own list routes and filters — renaming a filter it names fails `test_digest.py::test_every_check_names_a_real_list_and_real_filters`. A form field can offer `components/shared/AiDraftButton.tsx` ("Draft with AI"): it only fills the field, the person saves, and each draft is logged as `draft_text` in `ai_tool_invocations`. `search_documents` answers from effective SOPs and Document Library files (`ai_assistant/doc_index.py`, Postgres full-text, rebuilt every 30 min by `ai_assistant.index_documents`); each passage is re-checked for the reader through the record's Chatter registration (`record_threads.can_open`: read verbs, then `visible_to`), and a library file quoted to someone is logged in its access log as `ai_read`. Design: `docs/AI_ASSISTANT_ARCHITECTURE.md` §13–15.

`document_library` (route `/document-library`; not `document_management`, which is the Word-template engine) keeps files in folders with per-group access (read/write/manage, inherited down the tree), immutable versions, tags, trash with retention, and a log of every download/preview; design and decisions in `docs/DOCUMENT_LIBRARY_DESIGN.md`. A record type joins it by registering in `document_library/registry.py` (`register_link_target`: who may change its documents, its study, when it is closed, where uploads are filed); its pages then show `components/shared/LinkedDocuments.tsx`. `qadm` is the first: `qadm/document_links.py` registers its five records, seeds the "Quality Assurance" root, pins documents at e-signature (the signed content covers pinned links only) and moved QADM's old attachments in (`attachments/registry.py` now refuses new QADM attachments). Dependencies run one way: `qadm` → `document_library` → `attachments`/`chatter`; the library imports no business module.

`substance_tracker` depends on `study_radar` (its custody records reference `sr_study`, and it writes to Study Radar's audit trail so a GLP inspection sees one chain). This one also runs the other way in one narrow place: `study_radar/services/substance_bridge.py` lets a study book or unbook an *existing* Substance Tracker register row onto itself (`manage_substances`, gated separately from baseline `read`), so a plain Study Radar role can do this with no Substance Tracker group of its own — a substance is one-to-many to study, and `st_substance_study_link` already modeled that many-to-many correctly before this crossing existed. Everything else about a substance (creating one, receiving it, weighing it, its chain of custody) stays entirely Substance Tracker's own domain; `study_radar` never imports anything else from it. See that file's own docstring for the full rationale.

`substance_tracker` also depends on `products` (`Substance.amount_received_unit_id`/`container_weight_unit_id` FK into `products.uoms`, the real Unit-of-Measure table, rather than a local pick-list — these are genuine convertible units of mass/volume, and `uoms` is where every other module keeps those; `substance_tracker/seed.py` tops up `products`' Weight/Volume UoM categories with the fine-grained units (mg, µg, mL, µL) its own locked, faithful-Odoo-port seed does not carry). `SubstanceConcentration.unit_id` is the one exception that stays on the local `st_reference_value` pick-list — a concentration ratio (mg/mL, %) has no home in `uoms`' single-factor-per-category model. The dependency runs one way — nothing in `products` imports from `substance_tracker`.

`substance_tracker` also depends on `maintenance`, the same way and for the same reason `chem_inventory` does: `Substance.balance_used_equipment_id` (the substance's own default balance) and `SubstanceUsage.balance_used_equipment_id` (the balance a particular checkout was actually weighed on) both FK into its `MtEquipment` register, picked from equipment whose category's `usage_key == "weighing"` via `GET /maintenance/equipment/options?usage=weighing`. The dependency runs one way — nothing in `maintenance` imports from `substance_tracker`.

`test_management` imports Study Radar's CSV/XLSX report renderer (`study_radar/services/reports/base.py`) for its record reports, read-only; nothing in `study_radar` imports from `test_management`. An ID number is unique per species, not per company (migration `e7a9c1d3f5b6`): hamster 1001 and rabbit 1001 are two animals.

`products` and `purchase` depend on `test_management` (they import its `Sex` enum onto `ProductTemplate`'s test-system columns and a purchase line's "converted to colony records" flag, both owned by `test_management`). The dependency runs one way — `test_management` imports nothing from `products` or `purchase`. `test_management` is a from-scratch port of the Odoo `test_management_system` addon (the colony of animals under test and their records); its models.py docstring records which parts of the Odoo design were deliberately not carried over and why.

`chem_inventory` depends on `substance_tracker` (it reuses that module's shared storage-location reference-value list rather than keeping a second copy). It also depends on `products` directly, the same way and for the same reason `substance_tracker` does (`Chemical.amount_received_unit_id`/`chemical_and_container_weight_unit_id` FK into `products.uoms`). It also depends on `maintenance` (`Chemical.balance_used_equipment_id` FKs into its `MtEquipment` register, picked from equipment whose category's `usage_key == "weighing"` via `GET /maintenance/equipment/options?usage=weighing`). All three dependencies run one way — nothing in `substance_tracker`, `products`, or `maintenance` imports from `chem_inventory`.

`pt_costing` depends on `products`, `sales`, `sequences`, and `partners` (it creates the per-estimate service product, the sales quotation, and the `EST/00042` estimate number through those modules' own service layers). The dependency runs one way — none of them import from `pt_costing`. `products.ProductTemplate` also carries a `use_in_quotation` boolean column owned by `pt_costing` (added directly to `product_templates`, the same shape `test_management`'s `is_test_system`/`species_id`/`sex` columns use on that same table) — a plain column, not an import, so it adds no live code dependency in either direction.

`veterinary` depends on `test_management` (cases, notes, treatments, reports and rounds all hang off `tms_test_systems`; it writes weights into `tms_weights` and mirrors each treatment plan into `tms_veterinary_treatments` through that module's own services, so the animal's Records tab stays the one history; since 2026-11-18 it also enters the animal's other health records there, the fourteen kinds from body temperature to dental, through `veterinary/services/records.py`, which calls Test Management's services under the veterinary verbs and links a record entered from a case in `vet_case_records`, addressed by kind and id with no foreign key so no `tms_*` table points back), `facility` (rooms), `study_radar` (a case's study and its Study Director, who is notified when a study animal is treated), `substance_tracker` (veterinary medicines, optional link on a plan), `calendar`, `chatter` and `sequences` (`vet_case`, the Odoo `VET00001` format). The dependency runs one way — no business module imports from `veterinary` (only the platform hooks every module gets: `company/services.py` seeding and the AI assistant's policy/reference maps); Test Management's animal page links to it in the frontend only, and Veterinary Care's Records panel reuses Test Management's record tabs through `tests/components/record-source.tsx` (which API and whose rights a tab uses). It is a port of the Odoo `veterinary_care` addon grown into a clinical record; `docs/VETERINARY_PORT_SPEC.md` is the field mapping and deviation log.

`environmental` depends on `synapse` through `synapse/api.py` only — the one Synapse module others may import (`register_feed`, `publish_feed_event`, `post_system_message`). Every alarm notification (`environmental/services/notify.py::dispatch`) also posts into Synapse channels subscribed to the `environmental.alarm` feed, best-effort, so a chat failure never costs an alarm its record or emails. Synapse imports nothing from business modules beyond Chatter's registry; its record cards find records through Chatter's registry, the sequences module's prefixes, and a route table of strings (`synapse/record_links.py`) — see `docs/decisions/0001-synapse-teams-parity.md` (D9, D10).

`voice_calls` is Synapse's voice/video/screen-sharing calls (WebRTC mesh, up to ten people, nothing recorded; built by Alf's team, `docs/synapse-calls/README.md`). It uses only `core.cache.publish_to_user`/`get_online_user_ids` and imports nothing from `synapse`; its events ride Synapse's stream (`lib/use-synapse-events.ts` → `synapse/components/calls/CallLayer.tsx`, mounted in the dashboard layout beside `SynapseRealtime`). It is `DENY` to the AI assistant, comes with Synapse as a home app (`RemoteApp.also_modules`), and only the tab holding a person's place on a call can leave it while that tab checks in (`vc_participants.tab_id`/`seen_at`). The relay is `VOICE_STUN_URLS`/`VOICE_TURN_URLS`/`VOICE_TURN_SECRET`/`VOICE_TURN_TTL`.

`synapse` keeps each study's team channel in step with the study without `study_radar` calling it: `synapse/linked_channels.py` names the team columns of `sr_study` as strings (`study_director_id`, `study_coordinator_id`, `lead_technician_id`, plus `is_glp` for the automatic legal hold) and a Synapse session hook re-syncs the channel whenever they change, in a savepoint so a chat failure never fails the study save. **Renaming one of those columns** means updating that file; `tests/api/v1/synapse/test_synapse_linked_channels.py::test_declared_team_columns_exist` fails until you do. Study Radar's backend imports nothing from Synapse; its study page shows the shared `OpenRecordChannelButton` (ADR 0001 D11 amendment).

`synapse` opens Word and Excel attachments in a live editor, where several members edit one file together, when an editor is configured (`synapse/live_docs.py`). The editor is Collabora Online, its own container beside the app (always part of the staging and production stacks; opt-in in dev through compose profile `editor`; nginx serves it under `/editor/`). It fetches and saves each file through three WOPI routes under `/synapse/wopi/`, let in by a signed pass for one user and one file, not a sign-in to the app (so those routes are CSRF-exempt by prefix in `core/middlewares.py`). Off unless `COLLABORA_URL` is set (the staging and production compose files set it to `FRONTEND_URL`); on, those two file types no longer download (`attachments.open_attachment`). Production's nginx is installed by hand on each host, so there `COLLABORA_CHECK_ROUTE` keeps the feature off until the editor answers at its public address (`live_docs._route_ready`): a host without the `/editor/` block of `infra/nginx/kamilora.conf.template` keeps downloading. The upload is never overwritten: each editing session adds a `synapse_attachment_versions` row, and every open, save and restore goes to `synapse_attachment_events`. The Versions screen (the clock button beside such a file) lists those copies, shows the text each one removed and added (`synapse/doc_diff.py`: words and cell contents only, compared in the app, never in the editor) and restores an earlier one by adding a new version. Settings: the "Synapse live editing" section of `infra/.env.staging.example` / `infra/.env.production.example`.

`school` (route `/school`, launcher card "School", permission app `school`: School Viewer / User / Manager) is the education core ported from EduTrac (Kamilora Phase 2; plan in `docs/PLATFORM_PLAN.md`). One package, tables `sch_*`: academic years and terms, grade levels, programmes and subjects, teachers, students and guardians, classes, class subjects and enrollments. It depends one way on `partners` (a guardian is a contact, created as a customer in the company's currency so fees can be invoiced to them; the primary guardian is the bill-to contact), `hr` (a teacher is an employee, `sch_teachers.employee_id`), `sequences` (`sch_student`, STU00001) and `chatter` (students and classes have audit trails). The later school apps (attendance, exams, fees) depend on it, never the reverse. Rules worth knowing before changing it: a year's state is computed from its dates (only "current" is stored, one per company, partial unique index); a student is in at most one class per year at a time (`uq_sch_enrollments_active`); a student leaving (graduated/transferred/withdrawn) ends their open enrollment the same day; promotion (`POST /school/classes/{id}/promote`) ends enrollments as promoted/repeated into a later year's class or graduates the students; students, classes and teachers with history are refused on delete (mark withdrawn/inactive instead). School days (`sch_settings.school_days`, 0 = Monday) bound timetables and registers. Periods, grade levels, programmes (with their subjects) and closures each have a "Fill in for me" button: ready-made Ghanaian lists, ticked to fit the school's level as read from its school type and grade level names (`services/period_presets.py::detect`); periods replace the day (refused when one has lessons), the others only add what is missing (`services/setup_presets.py`, data and the holiday arithmetic in `services/ghana_presets.py`, which needs the Eid dates and GES breaks topped up each year). Timetables live in `school` too: periods (`sch_periods`) and slots (`sch_timetable_slots`: class, term, weekday, period, class subject, teacher, room); a teacher or room can't be in two places in one period of a term (partial unique indexes plus a service check that names the clash); a class's grid is saved whole (`PUT /school/classes/{id}/timetable`) with one Chatter note on the class; `POST /school/terms/{id}/timetable/publish` writes each lesson onto its teacher's Calendar as a weekly series (`res_model="sch_timetable_slot"`, rows written directly, so no invitations), replacing the term's earlier lesson events. Closures (`sch_closures`, `/school/config/closures`: holidays and breaks, both dates count, never overlapping) take their days out of the calendar: publishing writes no lesson on them, any closure change marks the terms it touches as needing publishing again, and the dependent apps veto a closure through `school/services/closures.py::register_closure_check` (attendance refuses one covering days that already have registers, and takes no register on a closure day).

`attendance` (route `/attendance`, launcher card "Attendance", permission app `attendance`: Attendance Viewer / User / Manager, companion School Viewer) depends one way on `school`: one register per class per school day (`att_registers`, Chattered) with a line per student (`att_lines`: present, absent, late with minutes, excused). A register lists the students in the class *on that day* (`enrolled_on <= D` and (`ended_on` is null or `D < ended_on`)), so moves mid-term land in the right register; the date must be in a term of the class's year, on a school day and not in the future. Saving needs `create` for a new register and `update` for an existing one, checked inside the handler with `auth.dependencies.check_permission_now`. Deleting a register writes a note on the class's thread. Saving *today's* register (company time zone) emails the guardians (contacts with an address, one email per address) of each student newly marked Absent when the `attendance_absence_notices` kind is on, stamps `att_lines.guardian_notified_at` so a line is never notified twice, and notes it on the register (`attendance/services/notices.py`); past registers, Late and Excused send nothing. Both `school` and `attendance` are personal data to the AI assistant (`ai_assistant/tools/policy.py`).

`exams` (route `/exams`, launcher card "Exams", permission app `exams`: Exams Viewer / User / Manager, companion School Viewer) depends one way on `school` (Kamilora Phase 4; plan in `docs/PLATFORM_PLAN.md`). Tables `exm_*`: settings (class score/exam weights, pass mark, default scale), assessment types (class score or exam component), grading scales with bands (a band runs from its minimum up to the next band's) linked to grade levels and an optional BECE-style aggregate (fixed subjects plus the best N others, lower is better), the comment bank, assessments per class subject and term, scores (scored, absent = 0, exempt = left out), and term reports (`exm_report_sets` per class and term, `exm_student_reports` per student). An Exams User enters scores only for class subjects they teach (their sign-in's HR employee is the class subject's teacher); Managers have `any_class`, `delete`, `configure` and `publish`. A subject's roster for a term is the class's students on the term's last day, or who finished the year with it during or after the term (`services/common.py::in_class_for_term`); an elective (`SchSubject.is_core` false) has only the students linked in `sch_student_subjects` (Classes → Electives in School). Publishing a class's term reports freezes each card into `exm_student_reports.snapshot` (the broadsheet and student results read it from then on) and locks that class's scores for the term until reopened with a reason. Each published card is emailed to the guardians once (`emailed_at`) when the `exams_report_cards` kind is on (`services/notices.py`, task `app.tasks.exams.email_report_cards`; a direct `send_email` caller for the PDF attachment). Exams is personal data to the AI assistant.

`fees` (route `/fees`, launcher card "Fees", permission app `fees`: Fees Viewer / User / Manager, Manager adds `configure`, `bill`, `discount`, `void`; companion School Viewer) is school fees on accounting (Kamilora Phase 5; plan in `docs/PLATFORM_PLAN.md`). It depends one way on `school` and `accounting`: a bill (`fee_bills`, one live term bill per student per term, plus any number of `extra` bills) *is* an accounting customer invoice to the student's primary guardian, and the fee item behind each invoice line is in `fee_bill_lines`; a receipt (`fee_receipts`, sequence `fee_receipt`, RCT/2026/00001) groups one accounting payment per bill it pays (`fee_receipt_allocations`). Fees routes call accounting's services, so a bursar needs no accounting group. Bill status stores only draft/posted/cancelled; paid and partly paid come from the invoice's residual. Fee structures are per year and grade level, optionally per programme (most specific wins), with lines for every term or one term, new students only (no earlier term bill) and optional items (`fee_student_options`); discounts (`fee_discounts`) are applied at billing (percent on the line's `discount`, or folded into the price and named in the description when it would leave a fraction of a cent; fixed amounts lower the price). Payments are recorded against a student, to chosen bills or oldest due first, never more than owed; voiding a receipt cancels its payments. `fees/services/accounting_hooks.py` registers an accounting pre-draft guard: a fee invoice can't be cancelled or reset from Accounting, and Fees refuses to cancel a bill with payments applied until its receipts are voided. Emails (all through Celery, `app/tasks/fees.py`): `fees_bills`, `fees_receipts`, `fees_reminders`; the reminder beat job runs hourly and sends each company's overdue reminders at 08:00 its own time, capped per bill (`fee_reminders` logs each). Discount and optional-item changes are noted on the School student's thread; the School student page has a Fees tab. Fees is personal data to the AI assistant.

`website` (route `/website`, launcher card "Website" for any company, permission app `website`: Website Viewer / User / Manager, Manager adds `delete`, `publish`, `configure`) is a company's public site (Kamilora Phase 7a; plan in `docs/PLATFORM_PLAN.md`). Tables `web_*`. It imports no business module: content from other apps reaches a page through `website/sources.py::register_block_source` (School registers term dates in `school/website_sources.py`, Admissions the "Apply now" panel), the one website module, with `website/spam.py` and `services/public.py::site_for_host`, that another app may import. A site answers on its own hostname, never the app's: `web_domains` maps hostname to company, `frontend/proxy.ts` sends a site hostname (`APP_HOSTS`, else `SITE_BASE_DOMAIN`, else `*.localhost` in development) to the server-drawn `app/(site)/site/<host>/…`, where the root layout leaves the app's providers out (no sign-in, React Query or app settings on those pages), and only `/api/website/public/`, `/api/admissions/public/` and stored files answer there. Backend public routes read the hostname from `X-Site-Host`, are CSRF-exempt by prefix (`core/middlewares.py`) and rate limited per address; they return published content only. A page holds `draft_content` and `published_content` as JSONB lists of blocks, each validated by its schema (a new block type is a schema in `website/schemas.py`, a renderer in `components/website/blocks/Blocks.tsx` and an editor form; rich text is cleaned with `nh3` on save; no custom HTML). The editor preview and the public site draw with the same block components. Publishing snapshots the page (`web_page_versions`), a changed published address writes a redirect, and what has no thread of its own (settings, addresses, menus, redirects, media, deletions) is written to the site's thread (`web_sites`, `services/common.py::site_note`). Public forms and the admission form share the spam guard: hidden field, signed minimum-fill-time token, a link count, and Cloudflare Turnstile when `TURNSTILE_SITE_KEY`/`TURNSTILE_SECRET_KEY` are set. Email kind `website_form_submissions`. Deployment steps: `docs/SERVER_SETUP_GUIDE.md`, "Public websites".

`admissions` (route `/admissions`, shown as an Admissions section of the School app's sidebar, whose launcher card lists `admissions` as a sub-app; permission app `admissions`: Admissions Viewer / User / Manager, Manager adds `delete`, `decide`, `enrol`, `configure`; companion School Viewer) takes applications to a school (Phase 7a). Tables `adm_*`: one settings row (open or closed, dates, grade levels offered, documents asked for), applications (the guardians kept as typed in JSONB until enrolment) and their documents. It depends one way on `school`, `partners`, `sequences` (`adm_application`, ADM/2026/00001), `attachments`, `chatter` and `website`; none of them imports it. The public form (`/apply` on the school's site, `POST /admissions/public/apply`: multipart, the application as JSON in `payload`, one file per `doc_<key>`) and the family's status page (`/apply/status`, reference plus the secret `access_token`, never listed to staff) need no sign-in. What may happen to an application is one map, `services/applications.py::TRANSITIONS` (from → to → verb, button label, whether a reason is required); a decision needs `decide`, checked inside the handler; `enrolled` is reached only by `POST /applications/{id}/enrol` and nothing leaves it. Enrolling goes through School's services, which commit as they go: the student is created and the application tied to it at once, then guardians (a contact with the same email or phone is reused, so siblings share one) and documents (re-pointed as `attachments` rows on `sch_students`, same stored bytes) are added one by one, and one that fails is reported, not fatal. An enrolled application is read-only and can't be deleted. Email kinds `admissions_new_application` and `admissions_applicant_updates`. Admissions is personal data to the AI assistant.

**Offline mode** (Phase 7b; design in `docs/PLATFORM_PLAN.md`) lets a device its user set up on `/offline` take registers, enter scores and look up School records with no connection. The frontend core is `frontend/lib/offline/` (encryption under a PIN, IndexedDB store, queue, sync, the class-list rule) and the pages are `app/(dashboard)/offline/*` (ids in the query string, so the service worker `public/sw.js` can keep them as fixed paths; it never caches the API). The backend serves three bundles (`GET /school|attendance|exams/offline/bundle?scope=mine|all`, the classes picked by `school/services/offline.py::offline_classes`) and the two sheet saves accept a base to compare (`base_exists`/`base_updated_at` on `PUT /attendance/sheet`, `check_base` with each cell's `base` on `PUT /exams/sheet`) and `recorded_at` from a device that was offline; without those fields they behave as before. A change to the register rule (`attendance/services/common.py::in_class_on`, `day_problem`) must be mirrored in `lib/offline/roster.ts`. Company switch: `GET/PUT /company/offline-settings`.

`payroll` (route `/payroll`, shown as a Payroll section of the Employees app's sidebar) owns the permission app `hr_payroll` (groups Payroll User / Manager / Admin, unchanged names; Manager `compute`, Admin `configure`, `post`, `pay`, `reopen`, `delete`). It depends one way on `hr` (employees) and `accounting`. Tables `pay_*`: settings (SSNIT and PAYE switches, SSNIT rates 5.5/13 split Tier 1 13.5 and Tier 2 as the remainder, optional cap on insurable earnings, payroll journal and accounts; "Set up payroll accounts" creates 5110, 2110–2150 and a Salaries (SAL) journal), PAYE band sets with an effective-from date (`pay_tax_band_sets`/`pay_tax_bands`, each band a width, last open-ended; seeded with GRA's 2024 monthly bands, which an administrator must keep current), employee pay profiles with allowance/deduction components, monthly runs and payslips (every figure and line frozen as JSONB). The calculation is one pure function in `payroll/calculation.py`: round each figure to 2 dp half up, totals from the rounded figures. Posting writes one balanced entry dated the pay date or month end, whichever is earlier, and is refused when profiles changed since the last compute; paying writes Dr net salaries payable / Cr the chosen bank or cash journal; reopening (Admin, reason) reverses both. Payslips are emailed once each (`payroll_payslips` kind, `app/tasks/payroll.py`). Reports: payslips PDF, PAYE schedule and SSNIT contributions (PDF, XLSX), bank payment list (XLSX). Payroll is personal data to the AI assistant.

Budgets live in `accounting` (`accounting/budgets.py`, tables `acc_budgets`/`acc_budget_lines`, permission sub-app `budgets`: Budget User / Manager / Admin, `approve` for every state change). A budget has a date range and one amount per income or expense account; draft → approved (whole budget read-only) or cancelled, back to draft with a reason, duplicate to a new range. Budget vs actual (`reports.py::budget_vs_actual_report`) reads posted lines only: expense actual = debit − credit, income = credit − debit, variance = actual − budget with a favourable flag; screen, PDF, browser-built XLSX. An account on a budget can't be deleted (archive it).

### Apps per company (Settings → Apps)

Two layers decide which apps a company's users are offered (`core/apps.py`): the deployment ceiling `config.ENABLED_APPS` (env; None = every app) narrowed by `Company.installed_apps` (Settings → Apps, `GET/PUT /company/apps`, admin only; None = every offered app). Ids are launcher ids from `frontend/lib/apps-registry.ts`. Dashboard and Settings (`CORE_APPS`) can't be uninstalled. `/users/me` returns the result as `enabled_apps`, which the launcher, sidebar and widgets already filter on (`company_installed_apps` rides along in the response: an `exclude=True` field would be lost in FastAPI's response round trip). Uninstalling hides an app; it deletes nothing and does not block its API routes (RBAC still applies). Code that asks "is app X on for this company" uses `core.apps.app_enabled(app_id, config.ENABLED_APPS, company.installed_apps)` (see `synapse/catchup.py::ai_available`).

Invoice payment details (bank account, branch/routing code, SWIFT, free-text instructions) live on `Company` (`GET/PUT /company/payment-details`, admin only, a full replace) and print on the invoice's remittance page through `accounting/report_contexts.py::_company_ctx()["payment"]`. They are deliberately not on `GET /company`, which every signed-in user can read.

### Permissions / RBAC

Each module's `permissions.py` exports `APP_PERMISSIONS` — a dict of `app_name → role_name → [perms]`. These are synced to the `security_groups` table at startup. Endpoint protection uses:

```python
require_permission("accounting", ["read"])   # dependency injected into route
```

Frontend guards use `PermissionGate` component and `useAppPermissions()` hook.

A module's `permissions.py` may also declare `COMPANION_GROUPS` (and `OPENS_WITH`, defaulting to its own app names): the read-only groups every user gets along with any grant that opens the module, so one grant opens the whole module — the employee list can load departments, the RFQ form can pick vendors and products. Module-wise, not system-wide (`DEFAULT_GROUPS` is the system-wide one). `security_groups/services.py` keeps them in step on every change to a user's groups and at startup (`backfill_companion_group_memberships`); `user_groups.granted_via` records who granted a row (NULL = an administrator, `default`, `companion:<module>`), and only companion rows are ever added or pruned by the sync. A companion an administrator takes off in Settings → Users stays off (`companion_group_opt_outs`) until granted by hand. Companions are read-only by validation at startup, never chain, and never put a card on the launcher (`grantedAppNames` in `lib/apps-registry.ts` skips `companion_group_ids` from `/users/me`).

A module's `permissions.py` may also declare `GROUP_LINKS`: `[((app, group), (app, group)), ...]`, "whoever is granted the first group gets the second with it", for two modules that are one job. `veterinary` links Test System User to its own User and Test System Super User to its own Manager (who deletes a record and countersigns a physical exam, as the Super User did), because an animal's health records are entered in Veterinary Care and are read-only on the test system's page; Test Management no longer has routes that write those fourteen kinds, only ones that read them. The same sync applies it (`linked_groups_for`, rows marked `linked:<module>`): added on the grant and at startup, pruned when the first group goes, left off once an administrator takes it off by hand. Unlike a companion, a linked group is a working grant: it may carry more than `read`, it puts its card on the launcher, and it brings its own module's companions. A module links only to its own groups, pair by pair, and links never chain (`validate_group_links`).

### Authentication

- **Access token:** Bearer, in-memory only (Zustand store, never persisted)
- **Refresh token:** HttpOnly, Secure, SameSite=Strict cookie — rotates on every use
- **Session limits:** `SESSION_IDLE_TIMEOUT_MINUTES` (30), `SESSION_IDLE_WARNING_SECONDS` (60) and `SESSION_MAX_HOURS` (24) in `core/config.py`, 0 = off, passed through in the staging/prod compose files with the two token lifetimes. They are the defaults: administrators set each one per company on Settings → Technical → Session Management (`session_settings`, a NULL column follows the environment; `auth/session_settings.py`), resolved as a `SessionPolicy` on every sign-in, renewal and activity ping, so a change applies at each session's next renewal with no restart (open tabs re-read `/users/me` after a renewal). The browser counts keyboard/mouse/touch across tabs (`lib/idle-tracker.ts`), shows a countdown and signs out on the limit (`auth-context.tsx`); the server enforces the same limits (`auth/session_limits.py`): refresh refused past `refresh_tokens.last_activity_at` + idle or `session_started_at` + max, the access token carries the session end as `sxp`, and `POST /auth/activity` is the only thing that moves activity forward (the timer refresh never does). Long operations hold the session with `holdActivity()` (uploads via `apiClient.postForm`, AI answers).
- **IP restriction and apps available from home:** a user's `allowed_ips` (Settings → Users) is their office network: empty = sign in from anywhere, listed = only from those addresses/ranges. Their `remote_apps` (same form, needs a list) are the apps they may still open from elsewhere: sign-in is then allowed from anywhere (always with the emailed code, a trusted browser never skips it; the login event says `off_network`), and outside the list only those apps answer, checked on every request so leaving the office applies at once. The check is a dependency `core/module_loader.py` attaches to every module's router (`auth/remote_access.py::network_guard`), not part of `require_permission`, so routes that name no app are covered; it refuses with code `office_network_only`, and the browser hides the other launcher cards and shows `OfficeNetworkOnly` on their pages (`/users/me` `off_network`). `REMOTE_APPS` in that file is the list an administrator can pick from (Calendar, Synapse). Add an app only after checking what it reads from other modules, since from home those are refused too, and open the read-only routes it needs in its `also_opens` (Calendar opens Facility's three summaries and `/users/directory`). Its launcher id and first route segment must equal the module name (`__tests__/auth/remote-access.test.ts`). The deployment-wide `IP_ALLOWLIST` env var is a separate middleware and is not passed to the production containers.
- **CSRF:** Double-Submit Cookie — backend sets `kamilora_csrf_token` readable cookie; client reads and echoes in `X-CSRF-Token` header on every mutating request
- **Offline auth state:** `useAuth().state.status` can also be `"offline"` (no server, device unlocked with its PIN; `state.user` is then only `{id, name}`). Code that needs the server keeps checking for `"authenticated"`; the dashboard layout shows only `/offline/*` in that state. A deactivated account is refused on token refresh with code `account_inactive` (refresh outcome `inactive`), which deletes the device's offline data.
- **Rate-limited routes:** a route with `@limiter.limit` that returns plain data must take `response: Response` (slowapi adds its headers there; the limiter is off in tests, so only `tests/core/test_public_rate_limits.py` catches a missing one).
- **SSO:** Azure AD OAuth2 at `/auth/sso-callback`
- **OTP:** 4-digit, 5-minute Fernet-encrypted TOTP for email verification and password reset

### Frontend routing (`frontend/app/`)

```
(auth)/          # Unauthenticated: login, signup, SSO callback, password reset
(dashboard)/     # Protected: all business modules — layout.tsx adds sidebar
```

`(dashboard)/layout.tsx` checks auth state; unauthenticated requests redirect to `/login`.

### Frontend data layer

- **HTTP client:** `lib/api-client.ts` — wraps `fetch`, attaches Bearer + CSRF, handles 401 → silent refresh (with shared lock to avoid thundering herd)
- **Cache:** TanStack React Query — 30s staleTime, 5-minute gcTime. Query keys live in `lib/query-keys.ts`
- **Module API utilities:** one file per domain (`lib/accounting.ts`, `lib/hr.ts`, etc.) — exports typed fetch functions and TypeScript interfaces that mirror backend schemas

### Multi-region

Production runs four independent Docker Compose stacks (US, AU, UAE, Kenya) with separate databases. Region-scoping works at three levels:

1. **Feature flags:** `config.FEATURE_<NAME>` env var — runtime conditional. An animal's fourteen health-record types each have one, on by default (`FEATURE_TB_TEST_TAB`, `FEATURE_WORMING_TAB`, … in `test_management/record_types.py`): set to false, the type is not offered in Test System Management or Veterinary Care, leaves the clinical history and takes no new record; nothing is deleted. A new flag also goes in the staging and prod compose files, or the container never sees it
2. **Router gating:** `ENABLED_REGIONS = {"ke"}` in a module's `__init__.py` — entire router skipped at startup for other regions
3. **Migration gates:** `region_only("ke")` helper in Alembic migration files — DDL skipped for other regions

### File storage

`core/storage.py` provides a dual-backend abstraction: Cloudflare R2 (when all `R2_*` env vars are set) with local filesystem fallback. All files are stored with `Content-Disposition: attachment`.

### Monitoring

A central self-hosted server (Grafana, Prometheus, Loki, GlitchTip, Uptime Kuma) watches every region; each region VM runs a Grafana Alloy agent beside the app as its own compose project (`make prod-monitoring r=<region>`, `make staging-monitoring`). Runbook: `infra/monitoring/README.md`. In the app, `core/observability.py` sends errors to GlitchTip when `SENTRY_DSN` is set (no request bodies, locals or PII — keep it that way for GLP data) and serves API metrics on `METRICS_PORT` (9464). Metrics must never become a route on the app: nginx rewrites `/api/<x>` to `/<x>`, so a `/metrics` route would be public.

### Celery

RabbitMQ broker, Redis result backend. Beat schedule defined in `app/celery_app.py`:
- Token cleanup: 02:00 UTC daily
- SOP daily reconciliation: 02:00 UTC daily
- SOP reading propagation: every 15 minutes

---

## Key conventions

- **Emails name their kind:** queue `send_email_task.delay(to, subject, html, category=<kind>, company_id=str(company_id))` with a kind from `core/email_settings.py` (`AUTH` for sign-in emails, which always go; add a new `EmailKind` for a new notification). An administrator switches each notification kind on or off on Settings → Technical → Email Configuration; one nobody switched follows `EMAIL_NOTIFICATIONS_DEFAULT` (off in staging/prod). `tests/core/test_email_settings.py` fails on a `delay` without `category=` or a new direct `send_email` caller.
- **Schemas:** Use `model_dump(exclude_unset=True)` on update payloads so `PATCH` endpoints only touch provided fields. Service layer uses `setattr` generically — adding a new column to a schema is usually sufficient.
- **Accounting double-entry:** Journal entries (`AccountMove` / `AccountMoveLine`) must always balance (total debit = total credit). `MoveState.posted` is the canonical state for reports; draft entries are excluded.
- **Reports:** Report logic lives in `accounting/reports.py`, not `services.py`. Each report function takes `db, *, company_id, date_from/date_to/as_of_date`.
- **Alembic enums:** When adding a PostgreSQL `ENUM` column, the autogenerated migration will not create the type first. Manually add `sa.Enum(..., name="type_name").create(op.get_bind(), checkfirst=True)` before the `add_column` call in `upgrade()`.
- **Frontend components:** shadcn/ui components are added individually to `components/ui/`. The project uses the `radix-ui` unified package (v1) — import primitives as `import { Dialog as DialogPrimitive } from "radix-ui"` and wrap them with the shadcn pattern.
- **Dropdowns must be searchable:** never ship a bare native `<select>` for a dropdown field. Use `components/shared/SearchableSelect.tsx` (`value`, `onChange`, `options: {value, label}[]`, optional `placeholder`) so users can type to filter; for an optional field prepend a `{ value: "", label: "—" }` option to allow clearing. Entity pickers that already have a dedicated combobox (`PartnerCombobox`, `ProductCombobox`, `StudyCombobox`) keep using it. Applies to every module, new and existing code you touch. Exception: a short, fixed system enum (a status filter, a 2-4 level priority, a direction toggle) stays a plain `FilterSelect`/`ErpSelect` — search adds nothing to a 2-4-item list, and nothing in this app gives one combobox treatment.
- **Every module has search.** Every list/register page (and every config list longer than a screen) has a search box in its filter bar, backed by a `q` param on the list endpoint that matches the columns a user would type (number, name/title, code, description). Search text is stored in the URL with the other filters. Build the filter with `core/search.py::ilike_any(q, Model.col, ...)` — never `f"%{q}%"` (see CB-15 below).
- **List pages sort by clicking a column heading.** Clicking a heading sorts by that column **ascending**; clicking the same heading again flips to **descending**, and again back to ascending; clicking a different heading starts that one at ascending. The active column shows an up/down arrow; inactive sortable headings show a faint arrow on hover. Every column that maps to a real field is sortable (not action/checkbox columns).
  - Frontend: `lib/list-sort.ts` (`nextSort`, `sortParam`, `ariaSort`, `sortRows`) + `SortableTh` from `components/erp` (ERP-kit tables) or `components/shared/SortHeader.tsx` inside your own `<th aria-sort={ariaSort(field, state)}>` (hand-rolled tables). `sort`/`dir` are two keys in the page's `FILTER_DEFAULTS` (`useUrlFilters`), so a sorted view is a shareable link; reset to page 1 on sort change. Omit `sort` from the request when no heading has been clicked (`sortParam` returns `undefined`) so an untouched page sends the same request as before.
  - Backend: the list endpoint takes `sort: str | None = Query(None)` — a column key, `-`-prefixed for descending. Resolve it with `core/sorting.py::apply_sort(query, sort, <MODULE>_SORT_COLUMNS, default=..., tiebreak=Model.id)` against a per-module whitelist `dict[str, Column]`. Text columns go in the map as `func.lower(col)` so sorting is case-insensitive (SR-BUG-27). An unknown key falls back to the default order; the primary key is always the final tie-breaker so a page boundary never splits or duplicates a row.
  - A list the API returns whole (small config lists) sorts client-side with `sortRows`, same click behaviour.
  - `chem_inventory`'s older "Sort by" dropdown + direction toggle predates this rule; new and touched pages use clickable headings.
- **Nav config:** Adding a new report or page requires updating `frontend/lib/nav-configs.ts` to appear in the sidebar.
- **Frontend page types — list / kanban / form:** every dashboard page is one of these three shapes. **List and kanban views must always ship with pagination and bulk delete/create**, even on a brand-new page where nothing forces it.
  - **List:** prefer the shared kit in `components/erp/index.tsx` (`PageHeader`, `FilterBar`, `ListTable`, `Pager`) over hand-rolled table/pagination markup — it's what `products`/`inventory` already use. Older modules (`sales`, `purchase`, `partners`, `consultant_management`, `facility`, `hr`) instead hand-roll pagination (copy-pasted prev/next buttons + "Showing X–Y of Z") and bulk delete (checkbox column + selection state + a "Delete (N)" button gated by `PermissionGate`, confirmed through `components/shared/ConfirmDialog.tsx`, calling a `bulkDelete*` lib function and invalidating the query cache on success) — match that bulk-delete shape on new list pages regardless of which pagination kit you use; there is no shared bulk-actions component yet, so this is still copy-and-adapt.
  - **Kanban:** `components/study-radar/KanbanBoard.tsx` (`@dnd-kit/core`, status-grouped columns) is the only kanban view in the app today, and it has neither pagination nor bulk actions — don't copy it as-is; a new kanban view needs to add both itself.
  - **Form:** one client component per form, no shared form kit. Local `useState` per field, inline client-side validation that mirrors the backend's own rules, react-query for the data fetch and the save mutation.
  - **Bulk create:** there's no generic "bulk create" component — a page's "New" button just routes to a `/new` form. The one real bulk-create flow is CSV import (`products/components/ProductImportContent.tsx`: download template → upload → preview rows tagged create/skip/error → confirm) — reuse that shape for bulk create on a list/kanban page; there's nothing more generic to build on.
- **Confirmations:** never use the native `confirm()`/`window.confirm()` dialog — it's unstyled, blocks the main thread, and can't show a pending/error state. Use `components/shared/ConfirmDialog.tsx` instead (wraps `Modal.tsx`; takes `open/title/message/confirmLabel/pending/error/onConfirm/onCancel`, `destructive` for a red confirm button). Since a `Modal` renders a `<div>`, it can't be a direct child of `<tbody>`/`<tr>` — for a per-row confirm (e.g. a row's own delete/undo), lift the target id into state on the parent page component and have the row call an `onRequestX()` callback instead of confirming locally.
- **Capturing a value on destructive/state-changing actions:** same ban as above applies to `window.prompt()` — unstyled, blocking, no pending/error state. What replaces it depends on whether the value has an honest placeholder: a deletion "reason" doesn't block anything if left vague, so study-radar's panels (`AdvancesSection`, `AttachmentsPanel`, `ChangeOrdersPanel`, `MilestonesPanel`, `PpsPanel`) dropped the prompt entirely and send a fixed `"No reason provided."` string instead of building a dialog for it. A measured value has no honest placeholder — substance-tracker's check-in flow (`ReturnDialog` in `substance-tracker/substances/[id]/page.tsx`) records a controlled substance's real ending weight, so faking or skipping it would corrupt the chain-of-custody record; that one stays a real `Modal`-based form (local `useState` + a required input) instead of being removed.

---

## QA common bugs — rules every screen must meet

QA (staging, 2026-10-05 → 10-16) found the same ~30 faults in almost every module ("Common Bugs Across Modules", CB-01…CB-30). They keep coming back because each module re-implements validation, search and feedback by hand. **Use the shared helpers below instead of re-deriving them**, and treat each rule as an acceptance criterion for any screen you build or touch. Run the checklist at the end before calling a screen done.

### Shared helpers (use these, don't hand-roll)

| Need | Backend | Frontend |
|---|---|---|
| Search that treats `%` `_` literally | `core/search.py` — `ilike_any(q, *cols)`, `contains_pattern` + `escape=LIKE_ESCAPE` | — |
| Column sorting | `core/sorting.py` — `apply_sort` | `lib/list-sort.ts`, `SortableTh` (`components/erp`), `components/shared/SortHeader.tsx` |
| Plain, per-field validation errors | Automatic: `core/exception_handlers.py` rewrites every 422 as "<Field label> <plain rule>" and lists them in `details.fields`. In a `model_validator`, raise `core.validators.FieldValueError(field, msg)`; in a service, `raise field_error(field, msg)` | `lib/api-errors.ts` — `fieldErrorsFrom`, `formErrorFrom`, `clearField`, `isNotFound` |
| Date order / past-only dates | `core/validators.py` — `check_date_order`, `check_not_future`, `company_today` | `todayIsoInZone`, `isPastDue` (`lib/format.ts`), `OverdueBadge` |
| Names, codes | `clean_text`, `normalize_name`, `name_key`, `name_taken`, `clean_code` | — |
| Numeric bounds | `money`, `quantity`, `count` Annotated types; `MAX_MONEY`/`MAX_INT` | `DecimalInput`, `min`/`max`/`step` on inputs |
| DB constraint → message | `core/db.py` — `safe_commit`/`safe_flush` now name the cause (unique / in-use / not-null / check); `register_constraint_message(name, msg)` for a constraint's exact wording; oversize values → 422, not 500 | — |
| "Saved" confirmation | — | `toast("Saved")` from `lib/toast.ts` (`<Toaster/>` is mounted in the dashboard layout) |
| Unsaved-changes prompt | — | `useUnsavedChanges(dirty)` from `lib/use-unsaved-changes.tsx` → `{ guard, dialog }` |
| Deleted / unknown record | 404 | `components/shared/RecordNotFound.tsx` |
| Dates and times on screen | — | `useSettings().formatDate` / `formatDateTime` (company time zone + company date format) |

### Dates and times
- **CB-01 End before start.** Every date pair (start/end, from/to, received/expiry, effective/expiry, order/expiration, implemented/check-due) is checked on create **and** edit, client and server. On PATCH, compare the merged values (payload over the stored row). Message under the end field: "<End label> must be on or after <Start label>." (`check_date_order`; `strict=True` where equal makes no sense). Never let this surface as a 409 conflict or a 500.
- **CB-02 Past-only dates.** Fields that record something that already happened — received, occurred, completed, implemented, calibrated, opened, performed — must be ≤ today **in the company time zone** (`company_today`; frontend `max={todayIsoInZone(tz)}`). Applies to imports too.
- **CB-03 Due dates.** A due/target date in the past on a new record warns (or asks to confirm); open records past their due date show an Overdue badge in lists, detail pages and dashboards (`OverdueBadge`).
- **CB-04/05 One format, company time.** Render every date and timestamp through `useSettings().formatDate`/`formatDateTime` — never `toLocaleString()`, `new Date().toISOString().slice(0,10)` or raw ISO strings. Lists, details, audit trails, reports and exports use the same format.

### Numbers
- **CB-06 Negatives.** Every quantity, price, cost, rate, duration, sequence and count has a minimum (usually 0) on the input **and** in the schema (`Field(ge=0)` / `money` / `count`). Never flip a sign silently (`Math.abs`, stripping "-") — refuse with "<Field> can't be negative." Computed totals can never go negative (clamp adjustments/discounts).
- **CB-07 Huge numbers.** Every numeric field has a maximum matching its column (`Numeric(12,2)` → `MAX_MONEY`, `Integer` → `MAX_INT`). User input must never produce a 500.
- **CB-08 Letters in number fields.** Use `type="number"`/`DecimalInput`; the saved value always equals what is shown — never coerce "abc" to empty/0 silently.
- **CB-09 Decimals.** Money: currency + 2 decimals. Quantities: unit + configured precision. Schemas set `decimal_places`; inputs refuse extra decimals rather than rounding silently; totals are computed from the displayed (rounded) values. Don't render `Numeric` columns' raw strings (`100.0000`).

### Text
- **CB-10 Max length.** Every text input has `maxLength` equal to its column length, and the schema has the same `max_length`. The server message is "<Field> must be <n> characters or fewer." (automatic from the 422 handler).
- **CB-11 Overflow.** Table cells, pickers, breadcrumbs and titles truncate (`truncate` + `title={fullText}`); placeholders fit their field; header actions wrap (`flex-wrap`) or collapse; no horizontal page scroll at 1280 px or 375 px.
- **CB-12 Codes.** Codes accept letters, digits, `_` and `-` only, normalised to one case (`clean_code`).
- **Whitespace / HTML.** Trim on save; whitespace-only = empty → the normal "<Field> is required." message (never a Save that silently does nothing). Store and print text exactly as typed — escaped, never interpreted.

### Uniqueness
- **CB-13 Near-duplicate names.** Names that differ only by case or extra spaces are the same name: check with `name_taken(...)` (trim + collapse spaces + case-insensitive) on create **and** rename, and store `normalize_name(value)`. Message: "A <thing> named '<name>' already exists."
- **CB-14 Business keys.** Serial numbers, a sale-order link, "only one may be flagged X" — unique, with a message naming the record that already holds it.

### Search and lists
- **CB-15** All search goes through `ilike_any` / `contains_pattern` (escapes `%`, `_`, `\`). A search for `%` returns only rows containing `%`.
- **CB-16** Every register has search, filters and sort stored in the URL (`useUrlFilters`), a stable default sort, and filter labels that match the rows returned (an "Archived" tab shows archived rows; "Active and archived" shows both; the footer only says "filtered" when something is filtered).
- **CB-17 Labels, not codes.** One `<ENUM>_LABELS` map per enum in the module's `lib/*.ts`, used by lists, badges, messages, audit entries and exports — never render `in_progress`/`pending_effectiveness_check`. User fields show the user's name, never an id.
- Pagination + bulk delete per "Frontend page types" above.

### Messages and form feedback
- **CB-18** Show each API error under its field (`fieldErrorsFrom`); the banner only carries what no field owns (`formErrorFrom`). Client-side validation lists **all** missing required fields at once. Errors from a dialog render inside that dialog.
- **CB-19** A constraint failure says what to fix ("Code ZZB is already used", "This phase is used by 1 task and can't be deleted"). Check in the service before the write when you can name the conflicting record; `register_constraint_message` for the backstop. Never let the generic "A conflicting record already exists." stand for a date-order, in-use or duplicate-code error.
- **CB-20** Clear a field's error when it changes (`clearField`), clear all errors on successful save and on Cancel/Discard, and reset a dialog's state every time it opens (key it, or reset in the open handler).
- **CB-21** `toast("Saved")` after every successful save; Save is disabled until something changes again.
- **CB-22** Forms use `useUnsavedChanges(isDirty)`; wrap Discard/Cancel/Escape in `guard(...)`. Escape inside a dropdown closes the dropdown, not the form.
- **CB-23** Detail pages show `RecordNotFound` on a 404 (`isNotFound(error)`; don't retry 404s) — never "Loading…" forever.
- **Disabled buttons explain why** (tooltip/`title` or a note); an action that cannot succeed is disabled rather than enabled-and-silent.

### Audit trail (GLP — highest priority)
- **CB-24** Log create, every field change (readable old → new values, labels not codes, user names not ids), line/sub-record add/edit/delete, status changes, imports and deletes — with the user and a timestamp. One entry per change (no duplicate state-change entries).
- **CB-25** Invalidate the record's history/chatter query after every successful mutation so the panel and its count refresh without a reload.
- **CB-26** System-generated audit entries are never deletable (enforce on the API). Users may delete only their own comments, after confirmation, and that deletion is itself logged.

### Record lifecycle
- **CB-27** One "state → allowed actions / editable fields" map per model, **enforced on the API** (not only by hiding buttons). Locked, closed, done, cancelled, archived and disposed records are read-only and can't be used in new transactions. Reopening needs a reason and is logged. A field required to leave Draft must be editable in Draft.
- **CB-28** Every delete, archive, cancel and remove-from-use asks for confirmation (`ConfirmDialog`; a reason for GLP records). Records referenced elsewhere can't be deleted — return a 409 that says what uses them ("used by 3 studies") and offer archive.
- **CB-29** Transition guards live in one place per model and run **before** any signature dialog; when a guard fails the button is disabled with the reason shown. Nobody approves their own request. Use the one e-signature component (`SignatureConfirmDialog`) across quality modules.

### Layout and accessibility
- **CB-30** Header actions never cover the title/record number (title truncates, actions wrap or move to a menu). Icon-only buttons have `aria-label` + `title`. No native `alert/confirm/prompt`. Empty states and dashboards show zeros, not `—` or endless loading bars. One name per feature across menu, page title and breadcrumbs; the sidebar highlights the right item.

### Definition of done — check on every screen
- [ ] Dates: end ≥ start (create + edit, field message); past-only dates refuse the future; past due dates warn + Overdue badge; one format; company time zone
- [ ] Numbers: min and max on input and API; no 500 from user input; no silent sign change, rounding or clearing; letters refused; money = currency + 2 dp
- [ ] Text: `maxLength` = column length; long values truncate with tooltip; no horizontal scroll at 1280/375 px; codes restricted; trim + whitespace-only = empty
- [ ] Uniqueness: names unique ignoring case and spaces; business keys unique, message names the holder
- [ ] Lists: search box; `%`/`_` escaped; clickable sortable headings; search/filter/sort in the URL; pagination + bulk delete; labels not codes
- [ ] Feedback: field-level plain messages, all at once, inside dialogs; errors clear on change/save/cancel/reopen; "Saved" toast; unsaved-changes prompt; 404 state; disabled buttons say why
- [ ] Audit: every create/edit/line/status/delete logged with readable old → new; panel refreshes after save; system entries undeletable
- [ ] Lifecycle: closed/locked/archived records read-only on the API; reopen needs a reason; delete/archive confirm; in-use records can't be deleted (clear message); workflow guards before signatures
- [ ] Layout: actions never cover titles; icon buttons labelled; no native dialogs; empty states show zeros
