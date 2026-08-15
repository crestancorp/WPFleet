# WPFleet — Execution Status

**Last Updated:** 2026-08-15
**Current Phase:** Sprint 3 — **BUILD COMPLETE, AWAITING OPERATOR SIGN-OFF**. Next: Sprint 4 (WordPress discovery) per [`sprint_plan.md`](sprint_plan.md). Task list: [`sprint3_tasks.md`](sprint3_tasks.md)

---

## Active Workflow State

| Property | Value |
|---|---|
| **Active Subagents** | 0 |
| **Current Task(s) In Progress** | None — T1–T15 all built |
| **Completed Tasks (Sprint 3)** | T1–T15 (all 15) |
| **Lock / Busy State** | IDLE — blocked on a human, not on the system |
| **Test Suite** | **581 passed, 0 failed** — identical to the Sprint 2 close-out, confirming this sprint touched no application code |
| **Wireframe Checker** | `python docs/wireframes/check_wireframes.py --strict-nav` — **exit 0**, 166 checks passed, 0 failed |
| **Prototype** | 16 screens · 12 components · 18 pages walked · 178 links, 0 dead · 0 runtime errors |
| **⚠ Operator Sign-Off** | **PENDING — not done.** Sprint 3 is not closed until a human walks the prototype and the sign-off is recorded in `backend/tests/RESULTS.md` |

---

## Sprint 3 Exit Criteria

| Criterion | State |
|---|---|
| Operator walks the prototype end to end and signs off; sign-off recorded in RESULTS.md | **NOT MET — pending a human** |
| Every subsequent UI task can reference a wireframe by name rather than describing a screen from scratch | Met — 16 screens, rule documented in `docs/wireframes/README.md` |
| No change to `frontend/` or `backend/` — verified by the unchanged 581-test suite | Met — suite at 581; `git diff` over the sprint shows the only file changed outside `docs/wireframes/` is `backend/tests/RESULTS.md` |

**What is needed to close Sprint 3:** open [`docs/wireframes/index.html`](docs/wireframes/index.html) in a browser, walk every screen, flip each through `default / loading / empty / error / forbidden` using the switcher at the bottom right, and record the outcome as a new row in `backend/tests/RESULTS.md`. The checklist in `index.html` is deliberately unticked — a checklist pre-ticked by the agent that built the prototype is not a review.

---

## Sprint 3 Task Status Table
*Master task list source: [`sprint3_tasks.md`](sprint3_tasks.md) · all output lands in `docs/wireframes/`*

| Task ID | Task Name | Depends on | Status | Result / Notes |
|---|---|---|---|---|
| **T1** | Design tokens (`assets/tokens.css`) | — | Completed | 98 tokens extracted from `frontend/css/style.css` v1.0.0 + severity/confidence/spacing/radius/annotation additions, every one aliasing an existing ramp. All var() refs resolve; no empty values. |
| **T2** | Component library + gallery | T1 | Completed | 12 components on a global `WF`; `components.html` renders each in every state (17 promotion states, 4 severities, 3 confidence levels, populated + empty table, all 5 step statuses, open + closed modal). Zero console messages, zero hardcoded colours. |
| **T3** | Page shell, universal states, checker | T2 | Completed | Shell carries all 4 sidebar groups and all 10 routes rewritten for `file://`; persistent banner is static markup so it survives a JS failure; 4 universal states + `default` all render distinct content; `check_wireframes.py` exits 0 and was proven to FAIL on a deliberately broken screen (8/8 rules fired). |
| **T4** | Login + MFA challenge | T3 | Completed | `login.html`, `mfa.html`. Rejected-credentials and locked-account variants render a byte-identical message — asserted, so the sign-in page can never become an account-existence oracle. |
| **T5** | Workspace setup wizard | T3 | Completed | `setup.html`. 5 steps + review, all 6 asserted to render. Step 4 carries a deliberately ambiguous row proposed as `unknown`, because the heuristic does not guess on contradictory evidence. |
| **T6** | Dashboard | T3 | Completed | `dashboard.html`. Rendered panel numbers asserted to be exactly [1..14] per PRD §9.11. Critical drift carries the largest type on the page and sits above the fold. Panel 12 rendered as deferred, not omitted. |
| **T7** | EC2 instances | T3 | Completed | `instances.html`. Queued job shows `pending` (202 + runner), absent instance greyed to 0.55 opacity but never deleted, permission-gap banner with a copy-pasteable policy. |
| **T8** | Sites list + site detail | T3 | Completed | `sites.html`, `site-detail.html`. All 19 real `WordPressSite`/`Domain` column names asserted present, so later sprints cannot inherit an invented field. Propose-vs-confirm shown live on `php_version`. |
| **T9** | Topology + drift | T3 | Completed | `topology.html`. Nine-layer path table asserted in exact order; all 9 drift types at fixed severities, critical first; inferred and contradicting layers marked in the cell itself. |
| **T10** | Scans | T3 | Completed | `scans.html`. Four scan types, webshell + core-checksum findings with evidence, false-positive toggles, and the scan-expiry gate as the loudest element on the page. |
| **T11** | Backups + restore | T3 | Completed | `backups.html`. Restore modal names doc root, database and rollback path; typed confirmation asserted to arm the button only on an exact match. Checksum-mismatch backup has Restore disabled with the reason on the row. |
| **T12** | Promotions list + create plan | T3 | Completed | `promotions.html`, `promotion-create.html`. 9 distinct states rendered; changing the source was asserted to flip the derived direction, re-filter the target list and swap the gate badges. |
| **T13** | Plan review + promotion detail | T3 | Completed | `promotion-review.html`, `promotion-detail.html`. One precondition genuinely fails and Approve/Execute are disabled while Dry Run stays open. All 17 steps in exact order across 4 variants; Rollback asserted disabled pre-mutation. |
| **T14** | Jobs + audit log | T3 | Completed | `jobs.html`, `audit.html`. Restart-recovered job with its real reason string; permission gaps as structured data. Append-only verified by enumerating every control on the page and finding no edit/delete affordance. |
| **T15** | Prototype index + sign-off | T4–T14 | **Built; sign-off PENDING** | `index.html`, `README.md`. Scripted end-to-end walk: 18 pages, 178 links, 0 dead, 0 runtime errors, 17/18 render all five states. Backend suite unchanged at 581. **No operator has reviewed it.** |

---

## Sprint 2 Close-Out (Historical)

**Sprint 2 — COMPLETE.**

| Property | Value |
|---|---|
| **Completed Tasks** | R1–R24, R26, R28 (all non-deferred) |
| **Deferred** | R25 → Sprint 8 · R27 → Sprint 9 |
| **Test Suite** | **581 passed, 0 failed** (Sprint 1 baseline was 333) |
| **Live Close-Out Probes** | **16/16 passed** (`.venv/Scripts/python.exe scripts/closeout_probes.py`) |
| **Findings Closed** | 27 of 29 · C1, C3, C4, H1–H5, M1–M10, L1–L6, L8–L10 |

---

## Sprint 2 Resolution Tasks Status Table
*Master task list source: [`sprint1_feedback_resolve.md`](sprint1_feedback_resolve.md)*

| Task ID | Task Name | Dependencies | Status | Assigned Agent | Result / Notes |
|---|---|---|---|---|---|
| **R1** | Initialize version control | None | Completed | Main Orchestrator | Git repo initialized, `.gitignore` verified, initial commit created. |
| **R2** | Correct tracking records | R1 | Completed | Subagent-27f8a445 | Removed duplicate rows in status.md, updated RESULTS.md with honest manual/checkpoint records, marked Task 20 real-AWS run deferred to Sprint 9 (R27). |
| **R3** | Collapse double mounts to `/api/*` | R1 | Completed | Subagent-6a38c024 | Single mount `/api/*` across backend, frontend, & tests. 0 `api/v1` hits remaining. |
| **R4** | Bootstrap user creation script | R1 | Completed | Subagent-948a5715 | Standalone async `scripts/create_user.py` implemented, documented in README, 11/11 tests passing |
| **R5** | Enforce auth on all non-auth routers | R3, R4 | Completed | Subagent-ca95ca74 | Verified: 4 routers gated, 18 endpoints return 401 unauth, route-walk regression test, real-User attribution on confirm (Closes C1, L6) |
| **R6** | Startup guard on default SECRET_KEY | R1 | Completed | Subagent-80d700e2 | `validate_runtime_secrets()` env & key length checks enforced, 17/17 tests passing (Closes M3) |
| **R7** | Extend secret redaction & inverted tests | R1 | Completed | Subagent-09f0093b | Extended patterns for URIs, cookies, MySQL CLI, AWS keys; inverted fixtures 22/22 tests passing (Closes C3) |
| **R8** | WorkspaceConfig region authority & fail stranded jobs | R1 | Completed | Subagent-d6e5137e | `WorkspaceConfig` single region authority, client build exception handling in `fail_job`; 49/49 tests passing (Closes C4) |
| **R9** | Audit every authentication event | R4, R5 | Completed | Main Session | All 5 auth handlers audited incl. failures with IP (X-Forwarded-For aware); self-fulfilling checkpoint test de-fanged; no credential material reaches audit; 14/14 new + 72 auth-suite passing (Closes H1) |
| **R10** | Login throttling and lockout | R9 | Completed | Main Session | Migration 0005 adds lockout columns; app/core/throttle.py; 5 failures → 15m lock; wrong TOTP also counts; counters cleared only on complete auth; locked response indistinguishable from wrong password; 15/15 passing (Closes M10) |
| **R11** | Collapse duplicate job success statuses | R1 | Completed | Subagent-e8bf851c | Deleted `SUCCEEDED` enum, mapped alias at query boundary, added Alembic migration; 43/43 tests passing (Closes M5) |
| **R12** | Route status changes through state machine | R11 | Completed | Subagent-da4c7bdd | Enforced `transition()` helper across engine, discovery, runner; 13/13 tests passing (Closes H3) |
| **R13** | Adopt PRD §9.8 canonical promotion states | R12 | Completed | Subagent-8c895fd0 | 17 PRD promotion states, 17 execution steps in running, rebuilt ALLOWED_TRANSITIONS, 28/28 tests passing (Closes M1) |
| **R14** | Tighten rollback and completion edges | R13 | Completed | Subagent-1be6ba53 | Disallowed rollback from pre-mutation states, enforced post_cutover_validation -> completed path, 45/45 tests passing (Closes M2) |
| **R15** | Runner lifespan & async discovery | R12, R8, R5 | Completed | Main Session | FastAPI lifespan starts runner + restart recovery; POST returns 202; inline fallback when runner disabled; 8/8 new tests; full suite 580/580 (Closes H2) |
| **R16** | Script registry & non-blocking SSM polling | R7 | Completed | Subagent-038723e9 | Predefined script allowlist, parameter schema validation, async SSM polling; 36/36 tests passing (Closes H5) |
| **R17** | Report permission gaps as data | R11, R8 | Completed | Subagent-fd583dd3 | Permission gaps stored in `permission_gaps_json` on jobs with copy-pasteable IAM statements, discovery completes; 20/20 tests passing (Closes M7) |
| **R18** | Mark absent ALB/RDS inventory stale | R1 | Completed | Subagent-21451158 | Added `inventory_state` and `last_seen_at` to ALB & RDS with migration 0003; 60/60 tests passing (Closes M6) |
| **R19** | Route connectivity through AWS client factory | R8, R20 | Completed | Subagent-cc39e1c8 | Routed connectivity via `aws_client.get_client` in executor, narrowed exceptions; 30/30 tests passing (Closes M8) |
| **R20** | Extract shared `classify_intended_role` | R1 | Completed | Subagent-111a509b | Shared `role_heuristic.py` created for EC2 and RDS; 173 tests passing (Closes M9) |
| **R21** | Emit timezone-marked audit timestamps | R1 | Completed | Subagent-e9055b59 | `_as_utc_iso` helper added for JSON and CSV exports; 16/16 tests passed |
| **R22** | Explicit eager-load in reconcile | R1 | Completed | Subagent-8e58d9c7 | Added `selectinload(WordPressSite.instance)` in discovery reconcile; 16/16 tests passing (Closes L8) |
| **R23** | Return JSON for unmatched `/api/*` paths | R3 | Completed | Subagent-3242041a | Catch-all JSON 404 handler for `/api/*` routes; 10/10 tests passing (Closes L9) |
| **R24** | Normalize package layout & remove dual-import boilerplate | R15, R17 | Completed | Main Session | pythonpath=["."] in pyproject; 31 blocks / ~296 lines removed across 26 modules via AST rewrite; None-router fallback in api/__init__.py gone; 3 invocation styles verified; 580/580 (Closes L4) |
| **R25** | DB-level append-only audit enforcement | None | **DEFERRED** | - | Deferred to Sprint 8 per `sprint_plan.md` |
| **R26** | Empty directories resolution | R4, R16 | Completed | Main Session | `scripts/` populated by R4/R16/R28; `deploy/` → Sprint 9, `docs/` → Sprints 3 & 9, both scheduled in sprint_plan.md (Closes L10) |
| **R27** | Real read-only AWS discovery run | R5, R7, R8, R15, R17 | **DEFERRED** | - | Deferred to Sprint 9 per `sprint_plan.md` |
| **R28** | Sprint 2 close-out | All non-deferred | Completed | Main Session | 581/581 suite green; `scripts/closeout_probes.py` boots a real uvicorn server and re-runs the reviewer's checks over HTTP — 16/16 pass. **Probes caught 2 real bugs the suite missed** (see below) |
| **R28.1** | Bugfix — runner-dispatched discovery | R28 | Completed | Main Session | Every async discovery job failed instantly with `Invalid state transition from 'running' to 'running'`: the runner sets `running` before the handler, which set it again. All tests used the inline path so none caught it. Fixed with `allow_same=True`; added a regression test driving the real pipeline through the runner |
| **R28.2** | Bugfix — missing logger in alb_discovery | R28.1 | Completed | Main Session | `enumerate_albs: name 'logger' is not defined`. The module-level `logger` was present at commit 9a233e1 and dropped by a later edit to the file, so the paginator-fallback path raised NameError instead of logging. Restored, and swept all of `app/` for the same pattern (no others) |

---

## Sprint 1 Tasks Status Table (Historical Baseline)

| Task ID | Task Name | Dependencies | Status | Assigned Agent | Result / Notes |
|---|---|---|---|---|---|
| **Task 1** | Repo & monorepo scaffold | None | Completed | Subagent-Task1 | 2/2 tests passed. Monorepo layout ready. |
| **Task 2** | Database engine & session | Task 1 | Completed | Subagent-Task2 | 8/8 tests passed. WAL mode, Base, get_db ready. |
| **Task 3** | SQLAlchemy models | Task 2 | Completed | Subagent-Task3 | 10/10 tests passed. All 12 domain models verified. |
| **Task 4** | Alembic migrations | Task 3 | Completed | Subagent-Task4 | 6/6 tests passed. Alembic migrations up/down verified. |
| **Task 5** | Security core | Task 1 | Completed | Subagent-Task5 | 10/10 tests passed. Bcrypt, JWT, TOTP ready. |
| **Task 6** | Auth API | Task 3, Task 5 | Completed | Subagent-Task6 | 21/21 tests passed. Login, MFA, /me, password change. |
| **Task 7** | Audit log | Task 3 | Completed | Subagent-Task7 | 14/14 tests passed. log_audit, query, JSON/CSV export. |
| **Task 8** | Job engine & state machine | Task 3 | Completed | Subagent-Task8 | 25/25 tests passed. Transition tables & job engine CRUD. |
| **Task 9** | Job runner | Task 8 | Completed | Subagent-Task9 | 10/10 tests passed. Asyncio worker, heartbeats, restart recovery. |
| **Task 10** | Workspace config API | Task 3 | Completed | Subagent-Task10 | 27/27 tests passed. Config CRUD & connectivity checks. |
| **Task 11** | Frontend skeleton | Task 1 | Completed | Subagent-Task11 | 9/9 automated tests passed. Manual verification NOT PERFORMED (blocked by H4). |
| **Task 12** | Week 1 Checkpoint | Tasks 1-11 | Completed | Subagent-Task12 | 8/8 checkpoint tests passed; 142/142 full suite passed. |
| **Task 13** | AWS client factory | Task 2 | Completed | Subagent-Task13 | 30/30 tests passed. Session, client, region boundary. |
| **Task 14** | EC2 + SSM discovery | Task 13, Task 3 | Completed | Subagent-Task14 | 36/36 tests passed. Discovery, role heuristics, merge. |
| **Task 15** | ALB discovery | Task 13, Task 3 | Completed | Subagent-Task15 | 13/13 tests passed. ELBv2, listeners, rules, TG mapping. |
| **Task 16** | RDS discovery | Task 13, Task 3 | Completed | Subagent-Task16 | 45/45 tests passed. RDS metadata discovery & read guard. |
| **Task 17** | SSM executor | Task 13 | Completed | Subagent-Task17 | 23/23 tests passed. RunShellScript, secret redaction, S3. |
| **Task 18** | Discovery orchestration API | Tasks 8, 14-17 | Completed | Subagent-Task18 | 13/13 tests passed. Pipeline & partial-failure resilience. |
| **Task 19** | Infrastructure dashboard UI | Task 11, Task 18 | Completed | Subagent-Task19 | 16/16 automated tests passed. Manual UI checklist NOT PERFORMED (blocked by H4). |
| **Task 20** | Week 2 Checkpoint / Sprint 1 Close-out | Tasks 1-19 | Partially complete — real-AWS run deferred to Sprint 9 (R27) | Subagent-Task20 | 7/7 closeout tests passed; 333/333 full backend suite passed. Real-AWS discovery not executed, deferred to Sprint 9 (R27). |

---

## Polling Rules
1. If a poll triggers while subagents are actively executing (`Lock: BUSY`), the poll verifies subagent progress and discards without spawning conflicting duplicates.
2. When subagents complete their assigned tasks, the orchestrator updates `status.md` and `backend/tests/RESULTS.md`.
3. Ready tasks whose dependencies are satisfied are immediately queued and dispatched to subagents using one task per prompt.
