# WPFleet — Sprint Plan

**Authoritative schedule for the whole project.** Supersedes the week-by-week calendar in `development_plan.md` and PRD §18.3.
**Sources:** `Product-Requirements-Document.md`, `implementation_plan.md`, `technical_decisions.md`, `sprint1.md`, `sprint1_feedback.md`
**Resource:** 1 solo developer / AI-assisted

---

## Standing rules (apply to every sprint)

1. **Definition of done** — unchanged from `sprint1.md`: write the code → write unit tests → run them → append the result to `backend/tests/RESULTS.md`. Pure scaffold/UI tasks get a recorded manual **Verify** checklist instead. A task isn't done until all four steps are.
2. **Sprint 1 code is frozen.** Already-shipped modules change only for: (a) an item listed in `sprint1_feedback.md`, (b) a base-security defect, (c) unmet PRD scope. Refactors for taste are out of scope.
3. **No real AWS account contact before Sprint 9.** Sprints 2–8 exercise every AWS/SSM path through canned fixtures and a mock provider — the approach PRD §12 Phase 2 already calls for ("mock AWS/SSM provider"). This is an explicit amendment to `technical_decisions.md` §8, which assumed real-AWS dry-runs would serve as the integration test throughout.
4. **Versioned, allow-listed scripts only** (PRD §17). Every new SSM script ships with a version string and validated parameters — no free-form shell.
5. **The dry-run gate before the first live cutover cannot be skipped**, under any circumstance (PRD §18.2, `development_plan.md`).
6. Sizes are focused-work days at Sprint 1's observed pace, not calendar weeks. Sprint 1 delivered 20 tasks in a day; treat the totals as a range, not a commitment.

---

## Sprint map

| # | Sprint | Impl. phases | Size | Status |
|---|---|---|---|---|
| 1 | Foundation & read-only AWS discovery | 0.2, 1, 2, 3.1 | — | ✅ **Complete** (feedback closed in Sprint 2) |
| 2 | Feedback remediation & security gate | — | 2–3d | ✅ **Complete** — 27/29 findings closed, 581 tests green |
| 3 | UI wireframes & prototype lock | — | 2d | **Next** — tasks in [sprint3_tasks.md](sprint3_tasks.md) |
| 4 | WordPress discovery | 3.2–3.4 | 3d | |
| 5 | Topology mapping & drift detection | 4 | 3–4d | |
| 6 | Scanning, backup & restore | 5, 6 | 4d | |
| 7 | Promotion planner & Dev→Prod executor | 7.1–7.3 | 5d | |
| 8 | Prod→Dev sync, promotion UI & hardening | 7.4–7.6, 8.1–8.3 | 4d | |
| 9 | Management EC2, deployment & real-AWS validation | 0.1, 1.8 | 3d | |
| 10 | Pilot dry run & first live cutover | 8.4, 8.5 | 2–3d | |

Everything that touches the real AWS account — provisioning, deployment, discovery against live infrastructure, dry run, cutover — is concentrated in Sprints 9–10 by decision. See [Consequences of deferring real AWS](#consequences-of-deferring-real-aws).

---

## Sprint 1 — Foundation & read-only AWS discovery ✅

**Scope is exactly as written in [sprint1.md](sprint1.md); nothing in it is restated or revised here.** Tasks 1–20: monorepo scaffold, config/DB engine, 12 SQLAlchemy models, Alembic migrations, security core, auth API, audit log, job engine + 17-state machine, job runner, workspace API, frontend skeleton, AWS client factory, EC2/SSM/ALB/RDS discovery, SSM executor, discovery orchestration, instances dashboard.

**Status:** ✅ **Complete.** Code complete at 333/333 backend tests, independently re-run and confirmed in `sprint1_feedback.md` §1. The review findings it left open were closed in Sprint 2.

**Resolved against its own definition of done:**
- Task 20's real-AWS discovery run (**C2**) was never executed. **Deliberately moved to Sprint 9**, not carried as a Sprint 2 debt. The tracking records that wrongly claimed it complete were corrected (R2).
- All other findings in `sprint1_feedback.md` → closed in **Sprint 2**.

---

## Sprint 2 — Feedback remediation & security gate ✅

**Status: complete.** Executed as tasks R1–R28 in [sprint1_feedback_resolve.md](sprint1_feedback_resolve.md); per-task evidence in `backend/tests/RESULTS.md` and `status.md`.

**Outcome:**
- **27 of 29 findings closed** — C1, C3, C4, H1–H5, M1–M10, L1–L6, L8–L10.
- **2 deferred with a named sprint:** C2 (real-AWS discovery run) → Sprint 9 · L7 (DB-level audit append-only constraint) → Sprint 8.
- Test suite **333 → 581 passing, 0 failing**.
- `scripts/closeout_probes.py` added: boots a real uvicorn server and re-runs the reviewer's checks over HTTP. **16/16 pass.** Re-run it before Sprint 9.
- The probes caught **two bugs the green suite missed**: every runner-dispatched discovery job failed on a `running → running` transition (only the inline path was tested), and `alb_discovery.py` had lost its module-level `logger`, so the paginator-fallback path raised `NameError`. Both fixed, the first with a regression test.

**Goal:** Close every finding from `sprint1_feedback.md` that does not require a real AWS account, so no later sprint builds on a broken foundation.

**Scope** (finding IDs from `sprint1_feedback.md`):
- **Critical:** C1 auth on every non-auth router (+ regression test per router) · C3 extend secret redaction to all seven shapes, converted to "no secret literal survives" tests · C4 make `WorkspaceConfig` the single region authority and stop stranding jobs on mismatch.
- **High:** H1 audit all auth events · H2 start the job runner via `lifespan`, run discovery through it · H3 route every status change through `validate_transition` · H4 `scripts/create_user.py` bootstrap · H5 replace free-form `send_command` with versioned-script + validated-parameters, non-blocking polling.
- **Medium:** M1/M2 reconcile the promotion state set and rollback edges with PRD §9.8 · M3 startup guard on default `SECRET_KEY` · M4–M10 as listed.
- **Low:** L1 `git init` + first commit (20 tasks currently have no history — do this first) · L2 dedupe `status.md` · L4 fix the dual-import boilerplate · L5 drop the `/api/v1/*` double-mount · L6 real actor on confirm audit · L9 JSON 404s for `/api/*`.

**Exit criteria — all met:**
- ✅ Every router returns 401 without a token, proven by test (`test_api_auth_enforcement.py`, plus a route-walking test so new routers cannot regress silently).
- ✅ No secret literal from the fixture pack survives redaction — all seven rows of the reviewer's leak table redact.
- ✅ Job runner starts with the app via `lifespan`; discovery runs asynchronously through it, returning `202`.
- ✅ Full suite green (581 passed); RESULTS.md rows for every finding; repo under version control.

**Not in scope:** C2 (real-AWS run) → Sprint 9. L7 (DB-level audit append-only constraint) → Sprint 8. L10 (`scripts/`, `deploy/`, `docs/` contents) → filled by the sprints that own them.

---

## Sprint 3 — UI wireframes & prototype lock ← **next**

**Task breakdown:** [sprint3_tasks.md](sprint3_tasks.md) — 15 self-contained tasks (T1–T15).

**Goal:** Lock the complete UI surface as a static clickable prototype before any more screens are coded, so Sprints 4–8 build against an approved design instead of inventing one per feature.

**Scope:**
- `docs/wireframes/` — a self-contained static HTML prototype (no backend, canned data) covering every screen in PRD §8 and §9.11: login + MFA challenge, setup wizard, dashboard, instances, sites list, site detail, topology + traffic-path table, drift findings panel, scans, backups, promotions list, create-plan form, immutable plan review + approval, promotion detail (live step timeline + external-DNS panel), audit log.
- Design tokens and a component inventory (table, badge, modal, step timeline, severity chip, confidence badge) extracted into shared CSS — the single vocabulary later pages consume.
- Navigation and empty/error/loading states for each screen.

**Exit criteria:**
- Operator walks the prototype end to end and signs off; sign-off recorded in RESULTS.md.
- Every subsequent UI task references a wireframe by name rather than describing a screen from scratch.

**Not in scope:** Re-skinning the Sprint 1 pages (login, setup, dashboard, instances) beyond what the shared CSS change gives for free — rule 2 applies; behaviour does not change. Any functional gap the prototype exposes in those pages is logged, and fixed only if it is a PRD scope gap.

---

## Sprint 4 — WordPress discovery (Phase 3.2–3.4)

**Goal:** Discover WordPress installations, sites, and domains from SSM script output — parsed, redacted, and reconciled — with zero real instances involved.

**Scope:**
- `scripts/discover_wordpress.sh`, `scripts/discover_runtime_model.sh` — read-only, JSON out, credentials and salts never emitted.
- **Fixture pack:** canned script outputs covering hardened, legacy, and mixed runtime models; Apache and Nginx vhosts; multi-site-per-instance; missing wp-cli; malformed JSON. This is the substitute for a live instance and is a first-class deliverable.
- `backend/app/services/wp_discovery.py` — parse, match-or-create `WordPressSite`/`Domain`, `intended_environment` heuristic, proposed→confirmed merge preserving operator overrides, missing sites marked `stale` not deleted.
- `backend/app/api/sites.py` + WordPress endpoints on `discovery.py`.
- `frontend/pages/sites.html`, `site-detail.html` per the Sprint 3 wireframes.

**Exit criteria:** Every fixture parses to the expected records; no secret literal appears in any parsed output; a second run never overwrites a confirmed site; unit tests green.

---

## Sprint 5 — Topology mapping & drift detection (Phase 4)

**Goal:** Correlate DNS → ALB → target group → EC2 → vhost → doc root → RDS into a single traffic path, and flag drift. Highest-complexity logic in the project outside the promotion engine.

**Scope:**
- `dns_resolver.py` (CNAME chain resolution, Route 53 vs external classification) — resolution stubbed against fixtures.
- `topology_mapper.py` — six-layer correlation with high/medium/low confidence.
- `drift_detector.py` — all nine drift types from `implementation_plan.md` §4.3, with new/updated/resolved finding lifecycle.
- `api/topology.py` + topology and drift UI.

**Exit criteria:** Full-path fixtures resolve at high confidence; deliberately broken fixtures (no ALB rule, unhealthy target, prod domain on dev ALB, missing cert) produce exactly the expected findings at the expected severity; confirmed operator overrides survive a re-map.

---

## Sprint 6 — Scanning, backup & restore (Phases 5–6)

**Goal:** The two standalone safety tools the promotion engine depends on. Independent of each other; built together.

**Scope:**
- Scan scripts: `scan_core_checksums.sh`, `scan_plugin_integrity.sh`, `scan_suspicious_php.sh`, `scan_permissions.sh` · `services/scanner.py` · `api/scans.py` · scans UI · scan expiry policy that later gates promotion.
- Backup scripts: `backup_files.sh`, `backup_database.sh`, `restore_files.sh`, `restore_database.sh` — DB password never on a command line, checksum on every artifact, atomic swap with a rollback path · `services/backup_service.py` · `api/backups.py` · backups UI.

**Exit criteria:** Scan fixtures produce the expected findings including known false-positive shapes; restore path verifies checksums before touching a site and refuses on mismatch; no credential reaches argv or logs in any code path, asserted by test.

---

## Sprint 7 — Promotion planner & Dev→Prod executor (Phase 7.1–7.3)

**Goal:** The core of the product. Immutable plans and the 17-state execution machine, dry-run path included.

**Scope:**
- Promotion SSM scripts: package, stage, export/import DB, serialized-safe URL replacement, transform config, configure runtime (hardened model enforced on target), validate site, activate.
- `promotion_planner.py` — plan build, selective DB allow/deny lists, media strategy, DNS control classification, backup + rollback plan, preconditions (fresh scan, SSM online, disk space, no concurrent promotion, cert coverage), immutability past `approved`.
- `promotion_executor.py` — the state machine wired to the job engine (built on Sprint 2's H3/M1/M2 fixes), dry-run path skipping `activate`/`reload_services`/DNS, and the full rollback procedure.

**Exit criteria:** `test_url_replacement.py` proves serialized PHP survives replacement; every valid transition passes and every invalid one is rejected; dry-run completes through `validate_staged` and cleans up staging; an induced failure at each mutating step rolls back to the pre-promotion state.

---

## Sprint 8 — Prod→Dev sync, promotion UI & hardening (Phases 7.4–7.6, 8.1–8.3)

**Goal:** Complete the feature set and pass an internal security review, so Sprint 9 deploys something already believed correct.

**Scope:**
- `sync_executor.py` — Prod→Dev, no scan requirement, no approval gate, prod credentials must never land in a dev `wp-config.php` (asserted by test).
- Promotion UI: plan list, create-plan form, immutable plan review with MFA-gated approval, live step timeline, external-DNS panel.
- Phase 8.1 remaining unit tests · 8.2 SQLite app-DB backup to S3 · 8.3 security hardening pass: credential leakage review across all script outputs, TOTP enforcement on production-mutating endpoints, audit coverage of every privileged operation, DB-level append-only enforcement on `audit` (L7), S3 key path-traversal review.
- Independent second-opinion review of the drift logic and the promotion/rollback engine (PRD §18.4).

**Exit criteria:** Full suite green; security review written up with findings closed or explicitly accepted; feature-complete against `technical_decisions.md` §7 launch scope.

---

## Sprint 9 — Management EC2, deployment & real-AWS validation

**First contact with the real AWS account.** Everything before this ran on fixtures.

**Goal:** Put the finished application on its permanent host and find out where reality diverges from the fixtures.

**Scope:**
- Provision the management EC2: IAM instance role (least privilege, informed by which calls the app actually makes), VPC placement, security group restricted to VPN + allow-listed IPs, ALB hostname rule (`implementation_plan.md` §0.1).
- `deploy/wpfleet.service`, `deploy/deploy.sh`; push → pull → restart path working end to end (§1.8).
- Run the deferred **C2** validation, read-only, in this order: infrastructure discovery → WordPress discovery → topology mapping → drift review. Record instance count, ALB names and ARNs, RDS endpoints, SSM agent status per instance, and every `AccessDenied`.
- Reconcile findings against `technical_decisions.md` §6 assumptions (~65 sites, ~5 instances, `proddb.qiaws.edu`, mixed hardening) and against PRD §16.2's open items; fix parser and heuristic gaps the real data exposes.
- Confirm the S3 backup bucket; run one real backup and one verify.

**Exit criteria:** App runs as a systemd service behind the ALB; discovery populates real inventory; every divergence from the fixture assumptions is either fixed or logged with a decision; IAM policy is final.

**Explicit risk:** this is the sprint where fixture-vs-reality gaps surface all at once. It is sized short but is the most likely to overrun — see below.

---

## Sprint 10 — Pilot dry run & first live cutover

**Goal:** Launch.

**Scope:**
1. Full scan on the pilot site — low criticality, AWS-managed DNS (PRD §17).
2. Build a Dev→Prod promotion plan for the pilot; review it as an operator would.
3. **Execute as a dry run.** Non-negotiable gate.
4. Validate rollback by deliberately failing a dry-run step.
5. If clean: real plan, MFA approval, live execution, step-by-step monitoring, post-cutover validation.
6. If not clean: launch as "code-complete, cutover pending" rather than forcing it (PRD §18.3).

**Exit criteria:** Dry run completes and rollback is proven; first live cutover succeeds with post-cutover validation passing; audit log shows a complete record of the operation.

---

## Consequences of deferring real AWS

Deferring all real-account work to Sprints 9–10 is a deliberate call and it costs something worth naming once:

- `sprint1_feedback.md` rates the real read-only discovery run as "the highest-information action available." Holding it back means Sprints 4–8 validate discovery parsers, drift rules, and SSM scripts against **assumed** infrastructure shapes. If the real fleet differs — a different web server, an unexpected WordPress layout, an offline SSM agent, a missing IAM permission — that is discovered in Sprint 9 rather than Sprint 4.
- **Mitigations, built into the plan:** the Sprint 4 fixture pack deliberately includes hostile and inconsistent shapes rather than one happy path; every AWS-facing service keeps parsing separate from the boto3 call so a reality gap is a parser fix, not a redesign; Sprint 9 is scoped as a validation-and-repair sprint, not a deploy-and-done sprint.
- **Reserve buffer against Sprint 9**, not against Sprints 4–8. If the schedule slips, that is where it will slip.

The Aug 31 target from PRD §18 is superseded. It was never a hard deadline (`development_plan.md` risk section, `technical_decisions.md` §7: "build it right rather than cut corners").

---

## Related documents

| Document | Role after this plan |
|---|---|
| `sprint_plan.md` | **Authoritative schedule.** |
| `sprint1.md` | Sprint 1's task detail, preserved verbatim as the record of what was built. |
| `sprint1_feedback.md` | Sprint 2's backlog. Closed — see below. |
| `sprint1_feedback_resolve.md` | Sprint 2's task breakdown (R1–R28). Complete. |
| `sprint3_tasks.md` | Sprint 3's task breakdown (T1–T15). Next up. |
| `implementation_plan.md` | Per-phase technical detail, unchanged except the sprint-mapping amendment at its head. |
| `development_plan.md` | Superseded as a calendar; retains the risk and flexibility principles. |
| `technical_decisions.md` | Locked, with one recorded amendment to §8 (mocked AWS is now in scope for Sprints 2–8). |
| `status.md` | Live execution tracker, per sprint. |
