# WPFleet — Sprint 1 Plan

**Based on:** Product-Requirements-Document.md, development_plan.md, implementation_plan.md, technical_decisions.md
**Duration:** August 14 – August 28, 2026 (2 weeks)
**Resource:** 1 solo developer / AI-assisted

**Scope change from development_plan.md:** Management EC2 provisioning (originally the first bullet of Milestone 1.1) is deferred past this sprint. This sprint builds and tests the application entirely on the local dev machine — SQLite file, local AWS CLI credentials — per the "develop locally on Windows" workflow already defined in technical_decisions.md §9. The management EC2 gets provisioned once there's a working app to put on it, not before. Everything else in the original Phase 0/1/2 scope is unchanged, just reordered, with an explicit test loop attached to every task instead of deferred to Phase 8.

**End of Sprint 1 deliverable:** A fully scaffolded, locally-runnable FastAPI + SQLite application — auth, job engine, audit log, and full read-only AWS inventory (EC2/SSM/ALB/RDS) — validated against the real AWS account from your laptop, with an automated test suite covering every non-trivial piece of logic built so far. No EC2 instance, no WordPress discovery, no writes to AWS yet.

---

## Definition of done (applies to every task below)

Every task with real logic follows the same four-step loop:

1. **Write the code** for the files listed.
2. **Write unit tests** covering the specific cases listed.
3. **Run the tests** with the command given.
4. **Record the result** in `backend/tests/RESULTS.md` — append a row with date, task ID, command, pass/fail counts, and notes.

A task isn't done until all four steps are complete and tests pass. If a test fails and you move on anyway, log it as a follow-up in RESULTS.md rather than skipping it silently.

Pure scaffolding/config/frontend tasks that don't have meaningful logic to unit-test get a **Verify** step instead — a manual checklist, still recorded in RESULTS.md. Everything with actual logic (parsing, state transitions, redaction, matching, heuristics) gets real automated tests, matching the risk areas the PRD (§15) and implementation plan already flag as bug-prone: the state machine, discovery parsing, secret redaction.

## Before Task 1 — one-time environment setup

- Install Python 3.11+, git.
- `python -m venv .venv && .venv\Scripts\activate` (Windows).
- `pip install fastapi uvicorn[standard] sqlalchemy alembic aiosqlite boto3 pydantic-settings "passlib[bcrypt]" pyjwt pyotp pytest pytest-asyncio httpx`
- `git init`, create the private GitHub repo, first commit (empty structure).
- `aws configure` with your own read-only-capable AWS CLI credentials — used only for local discovery testing this sprint, never stored in the app or committed.
- Create `backend/tests/RESULTS.md` with the header row from the template at the bottom of this doc.

---

## Week 1 (Aug 14–20): Project scaffold & foundation

Goal: implementation_plan.md Phase 0.2 + Phase 1, minus EC2. By end of week, `uvicorn app.main:app --reload` runs locally, login works, and the DB schema is fully migrated.

### Task 1 — Repo & monorepo scaffold
**Files:** full folder structure from implementation_plan.md's monorepo layout (`backend/`, `frontend/`, `scripts/`, `deploy/`, `docs/`, `.gitignore`, `.env.example`, `README.md`, `backend/requirements.txt`, `backend/pyproject.toml`) — empty `__init__.py` files, no logic yet except a placeholder `main.py`.
**Code:** minimal FastAPI app with `GET /api/health` → `{status: "ok", version: "0.1.0"}`.
**Unit tests** (`backend/tests/test_health.py`): health endpoint returns 200; response body matches the expected shape.
**Run:** `cd backend && python -m pytest tests/test_health.py -v`
**Record:** append the result to `backend/tests/RESULTS.md`.

### Task 2 — Database engine & session
**Files:** `backend/app/config.py`, `backend/app/database.py`
**Code:** pydantic-settings config (`DATABASE_URL`, `SECRET_KEY`, `AWS_REGION`, `BACKUP_S3_BUCKET`, `LOG_LEVEL`); async SQLAlchemy engine with `aiosqlite`, WAL mode, session factory, `Base`.
**Unit tests** (`test_database.py`): engine connects to a temp SQLite file; WAL mode is active; session factory yields a usable session; settings load defaults and env-var overrides correctly.
**Run:** `python -m pytest tests/test_database.py -v`
**Record:** append to RESULTS.md.

### Task 3 — SQLAlchemy models
**Files:** `backend/app/models/{workspace,user,instance,alb,rds,site,topology,scan,backup,promotion,job,audit}.py` — full field lists from implementation_plan.md §1.1.
**Code:** all model classes, relationships, foreign keys.
**Unit tests** (`test_models.py`): instantiate and persist one row per model against an in-memory SQLite DB; verify FK relationships resolve (e.g., `WordPressSite.instance` loads the right `EC2Instance`); verify unique constraints raise `IntegrityError` on duplicate (`instance_id`, `hostname`, etc.); verify `AuditEntry` exposes no update/delete path.
**Run:** `python -m pytest tests/test_models.py -v`
**Record:** append to RESULTS.md.

### Task 4 — Alembic migrations
**Files:** `backend/alembic/alembic.ini`, `env.py`, `versions/0001_initial.py`
**Code:** wire `env.py` to `Base.metadata` and the async engine; autogenerate the initial migration from Task 3's models.
**Unit tests** (`test_migrations.py`): `alembic upgrade head` against a temp DB creates every expected table; `alembic downgrade base` leaves a clean DB; re-running `upgrade head` is idempotent.
**Run:** `python -m pytest tests/test_migrations.py -v`
**Record:** append to RESULTS.md.

### Task 5 — Security core
**Files:** `backend/app/core/security.py`
**Code:** `hash_password`/`verify_password` (bcrypt); `create_access_token`/`decode_token` (JWT); `generate_totp_secret`/`get_totp_uri`/`verify_totp` (pyotp).
**Unit tests** (`test_security.py`): hash→verify round-trips true, wrong password verifies false; JWT round-trips and rejects a tampered token; JWT rejects an expired token; TOTP verifies a code generated from the same secret and rejects a code from a different secret.
**Run:** `python -m pytest tests/test_security.py -v`
**Record:** append to RESULTS.md.

### Task 6 — Auth API
**Files:** `backend/app/api/auth.py`
**Code:** endpoints per implementation_plan.md §1.3 (`login`, `mfa/verify`, `mfa/setup`, `me`, `change-password`).
**Unit tests** (`test_auth_api.py`, FastAPI `TestClient`): correct password logs in; wrong password → 401; login with TOTP enabled returns an MFA challenge, not a token; `mfa/verify` with the right code issues a token; `/me` returns the authenticated user; `change-password` rejects a wrong current password.
**Run:** `python -m pytest tests/test_auth_api.py -v`
**Record:** append to RESULTS.md.

### Task 7 — Audit log
**Files:** `backend/app/core/audit.py`, `backend/app/api/audit.py`
**Code:** `log_audit(actor, action, resource_type, resource_id, details, ip_address)`; `export_audit(start, end, format)`.
**Unit tests** (`test_audit.py`): `log_audit` writes a row with a UTC timestamp; no ORM update/delete method is exposed for `AuditEntry`; `export_audit` returns correct JSON and CSV for a known date range.
**Run:** `python -m pytest tests/test_audit.py -v`
**Record:** append to RESULTS.md.

### Task 8 — Job engine & state machine
**Files:** `backend/app/jobs/engine.py`, `backend/app/jobs/state_machine.py`
**Code:** `create_job`, `advance_step`, `fail_job`, `cancel_job`, `get_stale_jobs`; transition tables for every job type, including the 17-state promotion machine from PRD §9.8; `validate_transition`, `get_allowed_transitions`.
**Unit tests** — this pulls forward one of the four tests implementation_plan.md's own Phase 8 already calls out, just built now instead of at the end:
- `test_state_machine.py`: every valid transition in the promotion state machine passes; every invalid transition is rejected; rollback transitions correctly from any active state; dry-run flow skips `activate`/`reload_services`/DNS steps.
- `test_job_engine.py`: job creation persists steps in order; `advance_step` moves state forward; `fail_job` marks remaining steps failed; `get_stale_jobs` finds a job whose heartbeat is older than the timeout.
**Run:** `python -m pytest tests/test_state_machine.py tests/test_job_engine.py -v`
**Record:** append to RESULTS.md.

### Task 9 — Job runner
**Files:** `backend/app/jobs/runner.py`
**Code:** asyncio polling loop; heartbeat updates; exception handling → fail job + audit entry; restart-resume logic (jobs still `running` at boot get marked failed with a restart reason).
**Unit tests** (`test_job_runner.py`): a pending job with a fake handler gets picked up and dispatched; the heartbeat timestamp updates during execution; a handler exception marks the job failed and writes an audit entry; a simulated restart marks previously-`running` jobs failed.
**Run:** `python -m pytest tests/test_job_runner.py -v`
**Record:** append to RESULTS.md.

### Task 10 — Workspace config API
**Files:** `backend/app/api/workspace.py`
**Code:** `GET`/`PUT` workspace config; `GET /workspace/connectivity` — for now, calls a stubbed AWS check (real boto3 wiring lands in Week 2, Task 13).
**Unit tests** (`test_workspace_api.py`): `GET` returns the default/empty config; `PUT` updates account ID/region/ALB ARNs and persists; `PUT` rejects a malformed region string; connectivity endpoint returns the stub shape.
**Run:** `python -m pytest tests/test_workspace_api.py -v`
**Record:** append to RESULTS.md.

### Task 11 — Frontend skeleton
**Files:** `frontend/index.html`, `css/style.css`, `js/app.js`, `js/api.js`, `js/components.js`, `pages/login.html`, `pages/setup.html`.
**Code:** shell + hash router; fetch wrapper with auth header + 401 redirect; reusable table/badge/modal components; base styles.
**Verify (manual — no automated test yet):** app serves at `/`; login page renders and calls the Task 6 API; a failed login shows an error; a successful login redirects and stores the JWT in memory only, not `localStorage` (confirm via DevTools).
**Record:** append a RESULTS.md row marked "manual verification," pass/fail per checklist item.

### Task 12 — Week 1 checkpoint
Run the full suite: `python -m pytest -v`. Start the app (`uvicorn app.main:app --reload`) and walk through login → setup by hand. Confirm the audit log recorded the login.
**Record:** a summary row in RESULTS.md tagged "Week 1 checkpoint" with total pass/fail counts across all Week 1 tests.

---

## Week 2 (Aug 21–27): Read-only AWS discovery

Goal: implementation_plan.md Phase 2 in full, run against the real AWS account from your local machine. No management EC2 needed for this — discovery only needs a boto3 session with read permissions, which your local AWS CLI credentials already provide.

### Task 13 — AWS client factory
**Files:** `backend/app/services/aws_client.py`
**Code:** `get_boto3_session()` (default credential chain — the same code will pick up the EC2 instance role later with zero changes); `get_client(service_name)` scoped to the configured workspace region; error wrapper that logs permission gaps instead of raising.
**Unit tests** (`test_aws_client.py`): client is created with the workspace's configured region; a request for a region that doesn't match the workspace raises the boundary guard; a `ClientError` for missing permissions is caught and returned as a gap marker, not raised.
**Run:** `python -m pytest tests/test_aws_client.py -v`
**Record:** append to RESULTS.md.

### Task 14 — EC2 + SSM discovery
**Files:** `backend/app/services/ec2_discovery.py`
**Code:** paginated `describe_instances` (skip terminated, filter to workspace region); `intended_role` tag heuristic; `describe_instance_information` for SSM status; proposed→confirmed merge (new instances get `operator_confirmed=False`; confirmed instances keep their classification while SSM status/state refresh; instances missing from new results get marked terminated, never deleted).
**Unit tests** (`test_ec2_discovery.py`, mocked boto3 responses — canned JSON fixtures, not moto): parses instance ID/IP/VPC/subnet/type/state/tags correctly; tag heuristic classifies obvious dev/prod tags and falls back to "unknown" on ambiguous ones; a second discovery run doesn't overwrite an existing `operator_confirmed=True` record's role; an instance missing from new results is marked terminated, not deleted.
**Run:** `python -m pytest tests/test_ec2_discovery.py -v`
**Record:** append to RESULTS.md.

### Task 15 — ALB discovery
**Files:** `backend/app/services/alb_discovery.py`
**Code:** `describe_load_balancers`/`listeners`/`rules`/`target_groups`/`target_health`/`listener_certificates`; cross-reference target group instances to `EC2Instance` records.
**Unit tests** (`test_alb_discovery.py`, mocked ELBv2 responses): listener/rule/target-group parsing matches fixture data; a target group's registered instance resolves to the correct `EC2Instance` row; an unhealthy target is captured with its reason.
**Run:** `python -m pytest tests/test_alb_discovery.py -v`
**Record:** append to RESULTS.md.

### Task 16 — RDS discovery
**Files:** `backend/app/services/rds_discovery.py`
**Code:** `describe_db_instances`; `intended_role` heuristic from tags/endpoint naming. Explicitly does not attempt a database connection.
**Unit tests** (`test_rds_discovery.py`, mocked RDS responses): parses identifier/endpoint/port/engine/version/status correctly; asserts no database-connection call is ever made — this guards against scope creep, since PRD §9.3 is explicit that credentials are never touched at this layer.
**Run:** `python -m pytest tests/test_rds_discovery.py -v`
**Record:** append to RESULTS.md.

### Task 17 — SSM executor
**Files:** `backend/app/services/ssm_executor.py`
**Code:** `send_command` (`AWS-RunShellScript`, timeout, output-to-S3); `poll_command` (poll until terminal state, redact output); `cancel_command`; redaction regexes for DB passwords, WordPress salts, private keys, and authorization headers.
**Unit tests** (`test_ssm_executor.py`, mocked SSM client): polling loop terminates correctly on `Success` and on `Failed`; timeout is enforced; redaction strips each of the four secret patterns from sample output while leaving the rest intact; output over 24KB is read from the S3 path instead of the inline response.
**Run:** `python -m pytest tests/test_ssm_executor.py -v`
**Record:** append to RESULTS.md.

This task builds and tests the executor, but Sprint 1 doesn't point it at a real WordPress instance yet — that's Phase 3, next sprint. It's built now because Task 14's SSM status check shares the same boto3 SSM client, and this is the highest-risk piece of code for secret leakage per PRD §15, so it gets the same discipline as everything else instead of being rushed later.

### Task 18 — Discovery orchestration API
**Files:** `backend/app/api/discovery.py` — infrastructure endpoints only (`POST /discovery/infrastructure`, `GET /discovery/infrastructure/status`).
**Code:** job steps `enumerate_ec2 → check_ssm → enumerate_albs → enumerate_rds → reconcile`; reconcile matches target groups to EC2 instances and RDS endpoints to known infrastructure; partial-failure handling (e.g., ALB discovery fails but EC2 succeeded → EC2 results are still saved, the failure is reported, not swallowed).
**Unit tests** (`test_discovery_api.py`): a full run with every service mocked to succeed persists all records with job status `succeeded`; a run with ALB mocked to raise still persists EC2 and RDS results, marks the ALB step failed, and leaves the previous good ALB inventory in place — PRD §11 requires that a failed discovery run must not erase the last known valid inventory.
**Run:** `python -m pytest tests/test_discovery_api.py -v`
**Record:** append to RESULTS.md.

### Task 19 — Infrastructure dashboard UI
**Files:** `frontend/pages/instances.html`, `frontend/js/instances.js`, dashboard summary cards in `js/dashboard.js`.
**Code:** instance table (ID, hostname, state, SSM status badge, intended role, placement type, confirmed); "Run Infrastructure Discovery" button; "Confirm Classification" modal.
**Verify (manual):** running discovery populates the table; SSM status badges are color-correct (green/red/gray); confirming a classification persists and survives a second discovery run.
**Record:** append a RESULTS.md row, manual verification.

### Task 20 — Week 2 checkpoint / Sprint 1 close-out
1. Run the full backend suite: `python -m pytest -v`, capture the summary (total passed/failed).
2. Point discovery at the real AWS account (`us-west-2`, your local CLI credentials) and run it read-only. This is the first contact with real QI infrastructure — it doubles as an early check on which read permissions you actually have, before writing the instance-role IAM policy for the management EC2.
3. Record a final Sprint 1 summary row in RESULTS.md — total tests written, total passing, any open failures carried into Sprint 2.
4. Note anything real discovery reveals against the assumptions in technical_decisions.md §6 (instance count, ALB names, RDS endpoint) and flag mismatches.

---

## Explicitly deferred out of Sprint 1

| Deferred item | Original location | Why it waits |
|---|---|---|
| Management EC2 provisioning, IAM instance role, ALB target group registration | implementation_plan.md §0.1 | This is the point of the reorder — prove the app works before giving it a permanent home. |
| `deploy/wpfleet.service`, `deploy/deploy.sh` execution | implementation_plan.md §1.8 | Files can be written anytime; running them needs a live host. |
| `discover_wordpress.sh` / `discover_runtime_model.sh` against real instances | implementation_plan.md Phase 3 | Needs a target EC2 with WordPress and confirmed SSM connectivity — natural Sprint 2 opener once Task 20's real-AWS run confirms SSM status. |
| Topology mapping, drift detection, scanning, backups, promotion engine | implementation_plan.md Phases 4–7 | Depend on WordPress discovery data existing first. |

## Test results log

Create `backend/tests/RESULTS.md` before Task 1, with this header and one example row:

```markdown
| Date | Task | Command | Passed | Failed | Notes |
|---|---|---|---|---|---|
| 2026-08-14 | Task 1 | pytest tests/test_health.py -v | 2 | 0 | |
```

Append one row per task (or per run, if you iterate more than once on a task). For manual-verification tasks, use the same table with the checklist result in Notes instead of a pytest command.

## Open items that affect Week 2 accuracy

Pulled from PRD §16.2 — these are per-account facts, not blockers, but confirm them before Task 20's real-AWS run so the results mean something: AWS account ID and region, dev/prod ALB identification if not obvious from the console, and the S3 backup bucket name (needed for later sprints, not Week 2, but worth confirming while you're in the console).

STOP THE GEMINI SCHEDULE AFTER IT'S DONE IN ANTIGRAVITY
