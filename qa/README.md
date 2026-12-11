# Kamilora QA Playbook

A lightweight, repeatable QA process for Kamilora **until we hire a QA
engineer**. The goal is simple: **stop buggy code from shipping**, and have
**proof** in hand for every module so reviews and team meetings are grounded in
evidence, not vibes.

It has two layers, both reproducible by anyone on the team:

1. **Backend adversarial tests** (pytest) — probe security boundaries and edge
   cases, not just the happy path.
2. **Frontend E2E flows** (Playwright) — drive the *real* app as a *real user*
   and capture screenshots as proof.

Every QA cycle produces a **findings report** (`reports/`) you can paste into a
PR or present in standup.

---

## The two-track policy (read this first)

| The module was built by… | What we do |
|---|---|
| **You / the person running QA** | Find bugs **and fix them** in the same branch, then re-verify. |
| **A teammate** | **Do not silently fix.** Produce a findings report with severity + repro + proof screenshots, and **assign each bug back to the owner.** Bring it to the review/standup. |

Why: fixing a teammate's module behind their back loses context and ownership.
The report makes the bug undeniable (proof attached) and routes it to the person
who knows the code. When we hire a QA engineer, this report *is* their workflow.

---

## Prerequisites (one-time)

- Dev stack running: `make dev` (frontend `:3000`, backend `:8000`).
- Docker available (the browser runs in a container — no host browser needed).
- `qa/config.local.json` — copy from `config.example.json` and fill in **two test
  users in the same company** (user `a` should be an admin or hold the module's
  roles) and any fixture ids. This file is **gitignored** (never commit creds).

```bash
cp qa/config.example.json qa/config.local.json && $EDITOR qa/config.local.json
```

---

## Layer 1 — Backend adversarial tests

Convention: `backend/tests/api/v1/<module>/test_<module>_qa.py`, run per-module
(the full suite OOMs; the session DB also cross-contaminates — always per-module):

```bash
docker compose -f infra/docker-compose.dev.yml exec backend \
  pytest tests/api/v1/<module> -q -p no:cacheprovider --no-cov
```

A QA test is **adversarial**: a happy-path test proves the feature works; a QA
test proves it can't be *abused*. Checklist to cover for every module:

- **Tenant isolation** — company A cannot read/modify/leak company B's records (expect `404`, never data).
- **AuthN** — unauthenticated → `401`; user with no company → `403`.
- **AuthZ** — wrong role is blocked (`403`); a user can't act on records they don't own; permission inheritance is correct.
- **Input validation** — empty/oversized/malformed input → `422` with a message, never a `500` or silent accept.
- **Referential integrity** — foreign ids (e.g. `reply_to_id`, `parent_id`) must belong to the right scope; unknown ids → clean `4xx`, not a DB error.
- **Lifecycle/state** — edit/delete of the wrong thing is refused; deleted/cancelled records behave (e.g. can't edit a deleted message → `409`).
- **Counting/aggregation** — unread counts, totals, badges add up; your own actions don't inflate your unread.
- **Idempotency / abuse** — double-accept, re-invite-after-decline, replay; can't accept/act on someone else's item.

> Worked examples to copy: `tests/api/v1/synapse/test_synapse_qa.py`,
> `tests/api/v1/chatter/test_chatter_qa.py`.

---

## Layer 2 — Frontend E2E flows (browser)

Flows live in `qa/flows/<app>.mjs` and use `qa/lib/harness.mjs`. Run one:

```bash
qa/run.sh synapse          # drives the app, writes qa/reports/_runs/run-synapse.md + screenshots
WAIT=30 qa/run.sh chatter  # WAIT=<secs> idles first to let the auth rate-limit window clear
```

`run.sh` runs the flow inside the pinned Playwright image (`v1.60.0`) on
`--network host`, using the image's bundled browsers. Output:
- a transient run report `qa/reports/_runs/run-<app>.md` (step pass/fail + captured JS errors),
- screenshots in `qa/reports/_runs/<app>/` — copy the keepers into
  `qa/reports/assets/<report>/` when you write the findings doc.

**Write flows like a user, not a unit test.** Log in, click the real screens,
assert what a person would see, and `run.shot()` at each meaningful state. Start
from `qa/flows/_template.mjs`.

### Gotchas the harness already handles (don't relearn them)
- **Hydration race:** filling a login field before React hydrates silently drops
  the value — `login()` waits + verifies. (Symptom: "logged in" never happens, email field looks empty.)
- **Email sign-in code:** with `LOGIN_OTP_ENABLED` on (the default), a correct
  password opens a "Check your email" code dialog. `login()` types the code from
  `creds.getOtp()` if you pass one; otherwise it fails fast — point QA at a stack
  running with `LOGIN_OTP_ENABLED=false`.
- **Rate limits:** login/OTP endpoints are `5–10/min` **per IP**, shared across
  both browser sessions; `/auth/refresh-token` is `30/min` **per session**. Prefer
  `navSidebar()`/clicks over `page.goto` reloads after login anyway (each reload
  re-runs auth bootstrap). Use `WAIT=` between back-to-back logins.
- **Badges break exact selectors:** `Inbox` becomes `Inbox 3` — `navSidebar()` prefix-matches.
- **Runtime errors:** `run.track(tag, page)` records `pageerror`/`console.error`
  into the report — that's how you catch blank-page/silent crashes.

---

## The findings report

Per QA cycle, copy `reports/TEMPLATE.md` to
`reports/<YYYY-MM-DD>-<module>.md`, fold in the auto-generated `_runs/run-<app>.md`
results, attach the proof screenshots, and fill in: verdict, bugs (severity +
repro + proof + owner), what's verified, residual risks, and meeting talking
points.

> **Reports are kept local, not committed** — they carry proof screenshots that would
> bloat the repo. Only `reports/TEMPLATE.md` is tracked; everything else under
> `reports/` (dated reports, `assets/`, `_runs/`) is gitignored. Share a report by
> sending the markdown + its `assets/` folder, or paste it into the PR/standup.

**Severity guide:** now that there's a dedicated QA hire, use the Sev-1..4 / P1..4
matrix in `docs/ENGINEERING_OPERATIONS_HANDBOOK.md` §3.4 for anything going into Jira
— this supersedes the informal 🔴🟠🟡 scale below. Rough mapping if you're translating
an older report: 🔴 High ≈ Sev-1/Sev-2 (security, data loss/leak, crash on a core path)
· 🟠 Medium ≈ Sev-3 (wrong result or broken flow with a workaround) · 🟡 Low ≈ Sev-4
(cosmetic / edge-case / nice-to-have). Reports already written with 🔴🟠🟡 are left
as-is — this only changes the convention going forward.

---

## Module coverage status

Keep this current so the team can see at a glance what's been QA'd.

| Module | Backend QA | Frontend E2E | Last report | Verdict |
|---|---|---|---|---|
| Synapse | ✅ 13 tests | ✅ `flows/synapse.mjs` | `2026-06-04-synapse-chatter.md` | 🟢 PASS |
| Chatter | ✅ 10 tests | ✅ `flows/chatter.mjs` | `2026-06-04-synapse-chatter.md` | 🟢 PASS |
| HR / Employees | ✅ 16 tests | ✅ `flows/employees.mjs` | `2026-06-04-employees.md` | 🟢 PASS (2 High fixed) |
| HR / Training tabs | ✅ 17 tests | ✅ `flows/training.mjs` | `2026-06-09-hr-training-tabs.md` | 🟢 PASS (1 High fixed) |
| Partners | ✅ 19 tests | ✅ `flows/partners.mjs` | `2026-06-04-partners.md` | 🟡 NEEDS WORK (2 High backend → Nii; 2 Medium FE fixed) |
| Accounting | partial (module suite) | — | — | not yet |

---

## When you hire the QA engineer
Hand them this folder. The playbook is their process, the flows are their starting
suite, the reports are the audit trail, and the backend checklist is their
definition-of-done. Next steps for them: add frontend component (jest) tests,
turn the flows into a CI gate, and broaden the backend QA suites to every module.
