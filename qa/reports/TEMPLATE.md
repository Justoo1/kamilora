# QA Findings — <Module> — <YYYY-MM-DD>

**Tester:** <name>  ·  **Build/branch:** <branch @ commit>  ·  **Owner:** <who wrote it>
**Disposition:** ☐ Mine → fix now   ☐ Teammate's → document & assign back

> One-line verdict, e.g. "🟢 PASS — shippable; 1 medium bug found & fixed."
> or "🟡 NEEDS WORK — 2 high-severity bugs; not shippable until addressed."

---

## 1. Scope & method
- **Surface tested:** <endpoints / pages / flows>
- **Backend:** adversarial pytest — `tests/api/v1/<module>/test_<module>_qa.py` (N tests)
- **Frontend:** browser flow — `qa/flows/<module>.mjs` (run report: `qa/reports/run-<module>.md`)
- **Accounts used:** <user A (role), user B (role)>

## 2. Results at a glance
| Layer | Result |
|---|---|
| Backend module suite | NN/NN |
| Backend QA (adversarial) | NN/NN |
| Frontend E2E flow | NN/NN steps |
| Lint / typecheck | clean / issues |

## 3. Bugs found
For each: severity, what's wrong, how to reproduce, the proof, and status.

### BUG-1 — <short title>  ·  Severity: Sev-1 / Sev-2 / Sev-3 / Sev-4  ·  Priority: P1 / P2 / P3 / P4
_(see `docs/ENGINEERING_OPERATIONS_HANDBOOK.md` §3.4 for definitions; file a matching Jira ticket)_
- **Where:** `path/to/file.py:line` (`module`)
- **What:** <the defect, plainly>
- **Repro:** <exact steps / request>
- **Impact:** <data leak / wrong result / crash / UX>
- **Proof:** `assets/<module>/NN-label.png` and/or failing test name
- **Status:** ☐ Fixed (commit/PR) ☐ Documented → assigned to <owner>

## 4. Verified working (with proofs)
- ✅ <flow> — `assets/<module>/NN-...png`
- ✅ <flow> — ...

## 5. Residual risks / recommendations
Things that aren't bugs but the team should decide on (design choices, perf,
missing tests, accessibility, security posture). Mark each: decide / monitor / backlog.

## 6. For the meeting (talking points)
- What's solid and shippable.
- The N bugs, by severity, and who owns the fix.
- Decisions needed from the team.
- Coverage gaps a future QA hire should close.
