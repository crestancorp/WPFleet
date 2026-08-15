# WPFleet — Sprint 1 Feedback Resolution Tasks

**Closes:** every finding in [sprint1_feedback.md](sprint1_feedback.md) — C1–C4, H1–H5, M1–M10, L1–L10 (29 findings, 28 tasks).
**Sprint:** 2 (per [sprint_plan.md](sprint_plan.md)). Two tasks are explicitly deferred to later sprints and are tracked here so nothing is lost.
**Audience:** one task per agent prompt. Each task is self-contained and safe to re-run.

---

## How to work this list

**Idempotency contract.** Every task opens with an *Idempotency check*. An agent picking up a task runs that check first:
- If it already passes, the task is done — verify the *Done when* criteria, append a RESULTS.md row noting "already satisfied", and stop. Do not re-apply the edit.
- If it partially passes, complete only the missing part.

**Definition of done** (unchanged from `sprint1.md`): write the code → write the tests → run them → append a row to `backend/tests/RESULTS.md` with date, task ID, command, pass/fail counts, notes.

**Rules that bind every task:**
1. Never edit `backend/alembic/versions/0001_initial.py`. Schema changes get a **new** revision that depends on the previous head.
2. Do not widen scope. If you find a defect outside your task's *Closes* list, note it in RESULTS.md and leave it.
3. The full suite must be green before you hand back: `cd backend && python -m pytest -q`. Baseline is **333 passed, 0 failed**; your task should only ever increase the passing count.
4. Tests go in the existing `backend/tests/` layout, one file per task where a new file is called for.
5. Commit per task, referencing the task ID and finding IDs (e.g. `R5: enforce auth on all routers (C1, L6)`).

**Parallelism.** Tasks in the same wave with no shared files may run concurrently. **R24 is exclusive** — no other task may be in flight while it runs.

---

## Coverage map

| Finding | Task | Finding | Task | Finding | Task |
|---|---|---|---|---|---|
| C1 | R5 | H5 | R16 | M9 | R20 |
| C2 (records) | R2 | M1 | R13 | M10 | R10 |
| C2 (real run) | **R27** *(→ Sprint 9)* | M2 | R14 | L1 | R1 |
| C3 | R7 | M3 | R6 | L2 | R2 |
| C4 | R8 | M4 | R21 | L3 | R2 |
| H1 | R9 | M5 | R11 | L4 | R24 |
| H2 | R15 | M6 | R18 | L5 | R3 |
| H3 | R12 | M7 | R17 | L6 | R5 |
| H4 | R4 | M8 | R19 | L7 | **R25** *(→ Sprint 8)* |
| | | | | L8 | R22 |
| | | | | L9 | R23 |
| | | | | L10 | R26 |

---

## Dependency graph

```mermaid
graph TD
    R1[R1 git init] --> R2[R2 tracking records]
    R1 --> R3[R3 single mount]
    R1 --> R4[R4 create_user]
    R1 --> R6[R6 SECRET_KEY guard]
    R1 --> R7[R7 redaction]
    R1 --> R8[R8 region authority]
    R1 --> R11[R11 status vocabulary]
    R1 --> R18[R18 ALB/RDS staleness]
    R1 --> R20[R20 shared role heuristic]
    R1 --> R21[R21 audit tz]
    R1 --> R22[R22 eager load]
    R3 --> R5[R5 enforce auth]
    R4 --> R5
    R3 --> R23[R23 JSON 404]
    R4 --> R9[R9 audit auth events]
    R5 --> R9
    R9 --> R10[R10 login throttling]
    R11 --> R12[R12 transition helper]
    R12 --> R13[R13 PRD 9.8 states]
    R13 --> R14[R14 rollback edges]
    R12 --> R15[R15 runner lifespan]
    R8 --> R15
    R5 --> R15
    R7 --> R16[R16 script registry]
    R11 --> R17[R17 permission gaps]
    R8 --> R17
    R8 --> R19[R19 connectivity factory]
    R20 --> R19
    R15 --> R24[R24 import cleanup]
    R17 --> R24
    R24 --> R28[R28 sprint close-out]
    R10 --> R28
    R14 --> R28
    R16 --> R28
```

**Waves:**

| Wave | Tasks | Theme |
|---|---|---|
| 0 | R1, R2 | Version control + honest tracking records |
| 1 | R3, R4, R6, R7, R8, R11, R18, R20, R21, R22 | Independent fixes; unblock the rest |
| 2 | R5, R9, R10, R12, R19, R23 | Auth enforcement, audit, state-machine gateway |
| 3 | R13, R14, R15, R16, R17 | Job engine + executor correctness |
| 4 | R24, R25, R26, R27, R28 | Exclusive cleanup, deferrals, close-out |

---

# Wave 0

## R1 — Initialize version control

**Closes:** L1 · **Depends on:** — · **Size:** 15m

**Idempotency check:** `git rev-parse --git-dir` succeeds **and** `git log --oneline | wc -l` ≥ 1.

**Implementation:**
1. `git init` at `E:\projects\WPFleet` if no `.git` exists.
2. Verify `.gitignore` excludes: `.venv/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `.env`, `*.db`, `*.db-wal`, `*.db-shm`. Add any that are missing. **`wpfleet.db` and `backend/wpfleet.db` must not be committed** — they are local state.
3. Stage everything not ignored and make the first commit: `Sprint 1: foundation, auth, job engine, audit log, read-only AWS discovery (20 tasks, 333 tests)`.
4. Create the private GitHub repo and push, per `sprint1.md`'s pre-Task-1 setup and `technical_decisions.md` §9 (push → pull → restart is the deploy path).

**Done when:** clean `git status` apart from intentionally ignored files; `git log` shows the initial commit; no `.db` or `.env` file is tracked (`git ls-files | grep -E '\.(db|env)$'` returns nothing).

---

## R2 — Correct the tracking records

**Closes:** C2 (records half), L2, L3 · **Depends on:** R1 · **Size:** 30m

The feedback is explicit that `status.md` and `RESULTS.md` record Task 20 as complete when its defining deliverable never ran, and that Sprint 2 must not inherit that false premise. This task fixes the records only; the real AWS run itself is **R27**.

**Idempotency check:** `status.md` contains exactly one row per task ID **and** Task 20's row does not read `Completed` without a deferral note.

**Implementation:**
1. `status.md` — delete the duplicate `Pending` rows for Tasks 19 and 20 (currently lines 45–46, contradicting lines 43–44).
2. `status.md` — change Task 20's status to `Partially complete — real-AWS run deferred to Sprint 9 (R27)`. Keep the test counts; they are accurate.
3. `backend/tests/RESULTS.md` — add the rows `sprint1.md` required but that were never written:
   - Task 11 manual verification: app serves at `/`, login page renders, failed login shows an error, JWT held in memory not `localStorage`. Record honestly — several of these could not have been performed because no user exists (see R4). Mark them `NOT PERFORMED — blocked by H4` rather than inventing a result.
   - Task 19 manual verification: same treatment.
   - Task 12 and Task 20 checkpoint rows: add the full-suite totals (333/333).
   - A Task 20 row correcting the record: real-AWS discovery not executed, deferred to Sprint 9.
4. Add a line to `status.md` pointing at this file as Sprint 2's task list.

**Done when:** no task ID appears twice in `status.md`; RESULTS.md contains no claim that was not actually observed.

---

# Wave 1

## R3 — Collapse the double-mounted routers to a single `/api/*` prefix

**Closes:** L5 · **Depends on:** R1 · **Size:** 45m
**Do this before R5** — otherwise every auth dependency has to be added in two places.

**Idempotency check:** `grep -c "api/v1" backend/app/main.py` returns 0.

**Implementation:**
1. `backend/app/main.py:24-42` — delete the five `/api/v1/*` `include_router` calls, keeping only `/api/*`. This also removes the duplicate OpenAPI operation IDs.
2. **The frontend uses both prefixes** — update these call sites to `/api/*`:
   - `frontend/js/app.js` (or wherever it resolves) → `'/api/v1/auth/login'`
   - `frontend/js/dashboard.js` → `'/api/v1/workspace'`, `'/api/v1/workspace/connectivity'`
   Sweep with `grep -rn "api/v1" frontend/` and fix every hit; the remaining calls already use `/api/*`.
3. Grep the test suite for `/api/v1` and update those paths too.

**Done when:** `grep -rn "api/v1" backend/ frontend/ --include=*.py --include=*.js` returns nothing; full suite green; the app still loads and logs in by hand.

---

## R4 — Bootstrap user creation script

**Closes:** H4 · **Depends on:** R1 · **Size:** 45m
**Blocks R5** — once auth is enforced the app is unusable without this.

**Idempotency check:** `backend/scripts/create_user.py` (or `scripts/create_user.py`) exists and `python scripts/create_user.py --help` exits 0.

**Implementation:**
1. Create `scripts/create_user.py` — a standalone async script, no FastAPI import needed:
   - Args: `--username` (required), `--password` (optional; if omitted, prompt via `getpass` so it never lands in shell history), `--role` (default `admin`), `--database-url` (default from `app.config.get_settings()`).
   - Hash with `app.core.security.hash_password`. Never store or echo the plaintext.
   - **Idempotent by design:** if the username already exists, print `user '<name>' already exists (id=N)` and exit 0. Add `--update-password` to reset an existing user's password deliberately.
   - Write an audit entry via `app.core.audit.log_audit` with `actor="bootstrap-script"`, `action="user.create"`.
2. Guard against the classic footgun: refuse `--password` shorter than 12 characters unless `--force`.
3. Document usage in `README.md` under a "First run" heading.

**Tests** (`backend/tests/test_create_user_script.py`): creating a user persists a row with a verifying hash; re-running with the same username is a no-op and exits 0; `--update-password` changes the hash; an audit row is written.

**Done when:** running the script twice against a temp DB yields one user and exit code 0 both times.

---

## R6 — Startup guard on the default `SECRET_KEY`

**Closes:** M3 · **Depends on:** R1 · **Size:** 30m

**Idempotency check:** starting the app with the default `SECRET_KEY` and `APP_ENV=production` raises at startup.

**Implementation:**
1. `backend/app/config.py` — add `APP_ENV: str = "development"`. Keep the existing default `SECRET_KEY` value as the sentinel.
2. Add a `validate_runtime_secrets()` function in `config.py`:
   - If `SECRET_KEY` equals the built-in default **and** `APP_ENV != "development"` → raise `RuntimeError` naming the variable and how to set it.
   - If `SECRET_KEY` is shorter than 32 characters → raise regardless of environment.
   - If `SECRET_KEY` is the default and `APP_ENV == "development"` → `logger.warning` once, loudly.
3. Call it from the FastAPI `lifespan` (R15 introduces the hook; until then call it at module import in `main.py` and move it into `lifespan` as part of R15). Note this dependency in your handover if R15 is not yet done.
4. `.env.example` already carries `APP_ENV` and a `SECRET_KEY` placeholder — verify the placeholder is not the same literal as the code default, so copying the example still trips the guard.

**Tests** (`backend/tests/test_config_guard.py`): default key + `APP_ENV=production` raises; default key + `development` warns and proceeds; a 20-char key raises in any environment; a proper key passes.

**Done when:** the app refuses to start in a non-dev environment with the committed key.

---

## R7 — Extend secret redaction and invert the test strategy

**Closes:** C3 · **Depends on:** R1 · **Size:** 1.5h
**High risk area** — PRD §15 names remote discovery secret exposure as a major risk.

**Idempotency check:** a fixture line `mysql://wpuser:Sup3rS3cret@host:3306/wp` passed through `redact_secrets` contains no `Sup3rS3cret`.

**Implementation:**
1. `backend/app/services/ssm_executor.py` — extend `SECRET_PATTERNS` (currently lines 23–49, four pattern groups) with:
   - **Cookies:** `Set-Cookie:` and `Cookie:` header lines — redact the value, keep the header name.
   - **URI-embedded credentials:** `scheme://user:pass@host` for `mysql`, `mysqli`, `postgres`, `redis`, `amqp`, `http`, `https`, `ftp`.
   - **MySQL CLI forms:** `-p<value>` with no space or `=` (the `--password=` form is already covered), and `MYSQL_PWD=<value>`. These matter concretely: `implementation_plan.md` §6.1's backup scripts invoke `mysqldump`, and that output flows through this redactor in Sprint 6.
   - **AWS key material:** `AKIA[0-9A-Z]{16}`, `ASIA[0-9A-Z]{16}`, `aws_secret_access_key\s*=\s*<value>`, `AWS_SECRET_ACCESS_KEY=<value>`, and the 40-char base64 secret shape when preceded by a secret-key label.
   - **Generic connection strings:** `DB_HOST`/`DB_USER` are metadata and stay; only credential components are redacted.
2. Order matters — put the more specific patterns before the generic ones so a URI credential isn't partially matched.
3. **Invert the tests.** Create `backend/tests/fixtures/secret_lines.py` holding ~20 realistic secret-bearing lines with the secret literals declared separately as a list. Replace the six per-pattern assertions in `test_ssm_executor.py` with one test that runs every fixture line through `redact_secrets` and asserts **no literal from the secret list survives anywhere in the output**. Keep a companion test asserting non-secret content (paths, DB names, hostnames, versions) is preserved — over-redaction that destroys the discovery payload is also a failure.
4. Include all seven rows from the feedback's leak table as fixtures, so the exact reported regression is covered.

**Tests:** the inverted suite above, plus a test that redaction is idempotent (`redact(redact(x)) == redact(x)`).

**Done when:** all seven feedback table rows redact; no secret literal survives any fixture; discovery-relevant metadata is intact.

---

## R8 — Make `WorkspaceConfig` the single region authority, and stop stranding jobs

**Closes:** C4 · **Depends on:** R1 · **Size:** 1.5h

Two separate defects, both in the C4 finding: the wrong region authority, and an exception path outside every `try` that leaves a job `running` forever with a null error.

**Idempotency check:** setting workspace region to `us-east-1` with env `AWS_REGION=us-west-2` and triggering discovery returns a failed job with a populated `error_message` — not a 500 with a stranded job.

**Implementation:**

*Part A — region authority (PRD §9.1: one account and one region per workspace):*
1. `backend/app/services/aws_client.py:108-115` — `get_client` currently compares `region_name` against `settings.AWS_REGION` and raises `RegionBoundaryError` on mismatch. Change the authority: add `get_effective_region(db)` that reads `WorkspaceConfig.aws_region`, falling back to `settings.AWS_REGION` **only when no workspace row exists** (bootstrap default).
2. Keep `RegionBoundaryError` — but it must now fire when a caller requests a region that differs from the **workspace** region, which is the boundary PRD §9.1 actually describes. Since `aws_client.py` is sync and the config is in an async DB, pass the resolved region in from the caller rather than querying inside the factory: `get_client(service, region_name=<workspace region>)` with the guard comparing against a module-level "current workspace region" set once per job, or an explicit `workspace_region` argument. Prefer the explicit argument — no hidden global.
3. `backend/app/api/discovery.py:382-390` already resolves the region from `WorkspaceConfig`; keep that and make it the only resolution path.

*Part B — no job may be stranded:*
4. `backend/app/api/discovery.py:376-400` — the job is set `RUNNING` and committed at `:376-380`, then clients are built at `:393-400` **outside any try block**. Wrap the entire client-construction block in `try/except Exception` that calls `fail_job(db, job_id, error_message=...)` and re-raises as an `HTTPException(500)` — or, once R15 lands, simply fails the job and returns.
5. Audit the whole of `run_infrastructure_discovery` for any other statement between the `RUNNING` commit and the first step's `try` that can raise. Every one must be inside a handler that calls `fail_job`.

**Tests** (extend `backend/tests/test_discovery_api.py`): workspace region differs from env → job ends `failed` with `error_message` naming the region conflict and steps marked, not left `pending`; no workspace row → falls back to `settings.AWS_REGION`; a client-construction failure of any kind leaves no job in `running`.

**Done when:** the feedback's verified repro no longer reproduces.

---

## R11 — Collapse the duplicate job success statuses

**Closes:** M5 · **Depends on:** R1 · **Size:** 45m
**Blocks R12, R17** — do it before anything else touches job status.

**Idempotency check:** `JobStatus.SUCCEEDED` and `StepStatus.SUCCEEDED` no longer exist in `backend/app/jobs/state_machine.py`.

**Implementation:**
1. `backend/app/jobs/state_machine.py:66-88` — delete `SUCCEEDED` from both `JobStatus` and `StepStatus`. `COMPLETED = "completed"` survives; it is what the code actually writes.
2. Sweep for consumers that check both and simplify: `runner.py:412-418`, `:430`, `engine.py:164-170`, `:317`.
3. `list_jobs(status=...)` — accept `"succeeded"` as an alias that maps to `"completed"` at the query boundary, so any existing caller or stored value keeps working. Log a deprecation warning when the alias is used.
4. Data migration: new Alembic revision that runs `UPDATE jobs SET status='completed' WHERE status='succeeded'` and the same for `job_steps`. Both tables are empty today, so this is a no-op in practice — write it anyway so the migration is correct against any environment.
5. `sprint1.md` Task 18 text says job status `succeeded`; that expectation is now satisfied by the alias. Note it in RESULTS.md rather than editing `sprint1.md` (which is preserved as the record of what was built).

**Tests:** `list_jobs(status="succeeded")` returns completed jobs; no enum member named `SUCCEEDED` exists; migration up/down is clean.

**Done when:** one success value in the codebase; full suite green.

---

## R18 — Mark absent ALB and RDS inventory stale instead of leaving it current

**Closes:** M6 · **Depends on:** R1 · **Size:** 1h

`ec2_discovery.py:449-454` already does this correctly (marks missing instances `terminated`, never deletes). ALB and RDS have no equivalent.

**Idempotency check:** `ALB`, `TargetGroup`, and `RDSInstance` models each have an `inventory_state` column.

**Implementation:**
1. New Alembic revision adding to `albs`, `alb_listeners`, `alb_rules`, `target_groups`, and `rds_instances`:
   - `inventory_state: String(20), default 'present', not null` — values `present` | `absent`
   - `last_seen_at: DateTime(timezone=True), nullable` — set on every discovery run where the resource is returned by AWS
   - `rds_instances` also gets `updated_at` if it lacks one (it has one; ALB tables do not — add `updated_at` there).
   Note: `RDSInstance.status` holds the **AWS** status (`available`, `stopped`); do not overload it. `inventory_state` is WPFleet's own record of whether AWS still returns the resource.
2. `backend/app/services/alb_discovery.py` (`discover_albs`, from `:154`) and `backend/app/services/rds_discovery.py` (`discover_rds_instances`, from `:229`) — after upserting discovered records, compute `existing_keys - discovered_keys` and set those rows `inventory_state='absent'` with `updated_at=now`. **Never delete.** Mirror the EC2 pattern exactly.
3. Only mark absent when the discovery call itself **succeeded**. If it returned a permission gap or raised, leave the inventory untouched — PRD §11 forbids a failed run erasing the last known valid inventory, and marking everything absent is a soft form of erasing it.
4. Surface `inventory_state` in the API responses and grey out absent rows in the UI (`frontend/js/instances.js` pattern).

**Tests** (`backend/tests/test_alb_discovery.py`, `test_rds_discovery.py`): a resource present in run 1 and absent in run 2 becomes `absent`, still exists, and keeps its ID; a run that hits a permission gap leaves `inventory_state` unchanged; a resource reappearing flips back to `present` with a fresh `last_seen_at`.

**Done when:** deleted AWS resources are visibly stale rather than silently current.

---

## R20 — Extract one shared `classify_intended_role`

**Closes:** M9 · **Depends on:** R1 · **Size:** 1h

**Idempotency check:** `backend/app/services/role_heuristic.py` exists and both `ec2_discovery.py` and `rds_discovery.py` import from it.

**Implementation:**
1. Create `backend/app/services/role_heuristic.py` with `classify_intended_role(tags: dict, name_hints: list[str] | None = None) -> str` returning `dev` | `prod` | `unknown`.
2. Reconcile the two vocabularies. Current divergence: `rds_discovery.py:26-41` has `primary`; `ec2_discovery.py:19-34` has `developer`/`stg`; the two treat `nonprod` differently; tokenizers differ (`re.findall(r"[a-z0-9]+")` vs `re.split(r"[-_.\s/]+")`). Take the **union** of keywords, one tokenizer (`re.split` on `[-_.\s/]+` then lowercase), and one precedence rule.
3. **Preserve the behaviour the feedback verified as correct:** ambiguous or contradictory inputs return `unknown` rather than guessing. The reviewer probed `masterclass-site`, `demo-live`, and conflicting tags — add all three as regression fixtures. `unknown` is the safe answer; do not "improve" the heuristic into guessing.
4. Replace both implementations with imports. Keep `classify_rds_intended_role` as a thin deprecated wrapper if any test imports it by name, or update the tests.

**Tests** (`backend/tests/test_role_heuristic.py`): the same `Environment` tag classifies identically for EC2 and RDS inputs; the three adversarial fixtures return `unknown`; every keyword from both original lists still classifies as before.

**Done when:** one implementation, no behavioural regression in either discovery module.

---

## R21 — Emit timezone-marked timestamps in audit exports

**Closes:** M4 · **Depends on:** R1 · **Size:** 20m

The stored values are correct UTC and range filtering works (`_normalize_datetime` at `core/audit.py:23` was verified correct). The defect is only at the export boundary: SQLite drops `tzinfo`, so `isoformat()` emits `2026-08-14T13:10:09.673795` with no marker.

**Idempotency check:** a JSON export row's `timestamp` ends in `+00:00` or `Z`.

**Implementation:**
1. `backend/app/core/audit.py` — add a helper `_as_utc_iso(dt)` that attaches `timezone.utc` when `dt.tzinfo is None`, then returns `.isoformat()`.
2. Use it at both export sites: line 171 (JSON) and line 205 (CSV).
3. Do **not** change what is stored or how filtering works — that path is correct and tested.

**Tests** (extend `backend/tests/test_audit.py`): JSON and CSV exports both emit an offset; a round-trip parse of the exported string yields the same instant as the stored value.

**Done when:** an auditor reading the CSV can tell the timezone.

---

## R22 — Make the reconcile eager-load explicit

**Closes:** L8 · **Depends on:** R1 · **Size:** 20m

`reconcile_infrastructure` reads `site.instance` at `discovery.py:293` without eager loading. It works today only because the `EC2Instance` rows are loaded into the same session at `:140-142`, satisfying the lazy load from the identity map. The reviewer verified it does not currently raise. It will break if that ordering changes.

**Idempotency check:** `grep -n "selectinload" backend/app/api/discovery.py` shows a `WordPressSite.instance` load.

**Implementation:**
1. In `reconcile_infrastructure` (`backend/app/api/discovery.py:129`), add `.options(selectinload(WordPressSite.instance))` to the `WordPressSite` query feeding line 293.
2. Import `selectinload` from `sqlalchemy.orm`.

**Tests:** a reconcile test that loads sites in a **fresh** session with no prior `EC2Instance` query, proving the relationship resolves on its own.

**Done when:** reconcile no longer depends on query ordering.

---

# Wave 2

## R5 — Enforce authentication on every non-auth router

**Closes:** C1, L6 · **Depends on:** R3, R4 · **Size:** 1.5h
**The single most important task in this list.** Today an unauthenticated caller can read and export the entire audit log, rewrite the AWS account ID and region, trigger discovery jobs, and override operator classifications.

**Idempotency check:** `GET /api/audit` with no `Authorization` header returns **401**.

**Implementation:**
1. `get_current_user` already exists at `backend/app/api/auth.py:121` and is exported from `backend/app/api/__init__.py` — it is simply never used as a dependency. Apply it at the include site in `backend/app/main.py` (now single-mount after R3):
   ```python
   app.include_router(audit_router, prefix="/api/audit", tags=["audit"],
                      dependencies=[Depends(get_current_user)])
   ```
   Do the same for `workspace_router`, `discovery_router`, `instances_router`. Leave `auth_router` open and `/api/health` open.
2. **Mutating endpoints must take the real `User`**, not just be gated — so the actor in the audit trail is a person. Add `current_user: User = Depends(get_current_user)` as a parameter to:
   - `PUT /workspace/config` (`workspace.py:238`)
   - `POST /discovery/infrastructure` (`discovery.py:683`)
   - `PUT|POST /instances/{id}/confirm` (`instances.py:302`)
3. **L6:** `instances.py:338` hardcodes `actor = "operator"` in the confirmation audit entry. Replace with `current_user.username`. PRD §10 requires audit for "every privileged operation and mapping override" — an override attributed to a constant is not attribution.
4. Decide and document the static-file boundary: `StaticFiles` is mounted at `/` (`main.py:53`) and must stay public so the login page loads.

**Tests** (`backend/tests/test_api_auth_enforcement.py` — new file):
- **One 401 test per router**, so this cannot regress silently: audit, audit export, workspace GET, workspace PUT, instances list, instances stats, discovery trigger, discovery jobs.
- A parametrized test that walks `app.routes` and asserts every route under `/api/` **except** `/api/health` and `/api/auth/*` has an auth dependency — this catches routers added in later sprints.
- Positive path: the same endpoints return 200 with a valid token (uses R4's user creation).
- The confirm endpoint writes an audit row whose `actor` is the authenticated username, not `"operator"`.
5. Existing tests will break — they call these endpoints unauthenticated. Add a shared authenticated-client fixture in `conftest.py` and update the affected tests. Do **not** weaken the assertion to make them pass.

**Done when:** every row in the feedback's C1 evidence table returns 401; full suite green.

---

## R9 — Audit every authentication event

**Closes:** H1 · **Depends on:** R4, R5 · **Size:** 1h

`backend/app/api/auth.py` never imports `log_audit`. Login, failed login, MFA setup, MFA enable, and password change write nothing.

**Idempotency check:** a successful login writes exactly one `auth.login` audit row that the login handler itself created.

**Implementation:**
1. Call `app.core.audit.log_audit` from each handler in `backend/app/api/auth.py`:
   | Handler | Line | Action | On failure |
   |---|---|---|---|
   | `login` | `:210` | `auth.login` | `auth.login_failed` — include the attempted username and IP, never the password |
   | `mfa_verify` | `:267` | `auth.mfa_verify` | `auth.mfa_verify_failed` |
   | `mfa_setup` | `:332` | `auth.mfa_setup` | — |
   | `mfa_enable` | `:349` | `auth.mfa_enable` | `auth.mfa_enable_failed` |
   | `change_password` | `:383` | `auth.password_changed` | `auth.password_change_failed` |
2. Capture the client IP from `Request.client.host`, honouring `X-Forwarded-For`'s first entry when present — the app sits behind an ALB (`technical_decisions.md` §2), so `client.host` alone is the load balancer.
3. Failed logins for a **nonexistent** username still get an audit row (actor = the attempted string, marked unauthenticated). That is the signal R10 needs.
4. Never put the password, the TOTP secret, or the token in `details_json`.
5. **De-fang the self-fulfilling test.** `backend/tests/test_week1_checkpoint.py:169-178` writes the audit row itself, then asserts at `:316` that `auth.login` is present. Delete the `log_audit` call from the test. The assertion must pass because the *endpoint* wrote the row. This is the one place in the suite where a test created the condition it verified, and it hid this exact gap.

**Tests** (`backend/tests/test_auth_audit.py`): successful login writes one row with the right actor and IP; wrong password writes a `auth.login_failed` row; login for an unknown user writes a row; no audit row anywhere contains the password or TOTP secret; the rewritten checkpoint test passes without writing its own row.

**Done when:** the checkpoint test proves the endpoint audits, not that `log_audit` works.

---

## R10 — Login throttling and lockout

**Closes:** M10 · **Depends on:** R9 · **Size:** 1.5h

**Idempotency check:** the `users` table has `failed_login_attempts` and `locked_until` columns.

**Implementation:**
1. New Alembic revision adding to `users`: `failed_login_attempts: Integer, default 0, not null`; `locked_until: DateTime(timezone=True), nullable`; `last_failed_login_at: DateTime(timezone=True), nullable`.
2. `backend/app/api/auth.py` `login` handler:
   - Before verifying: if `locked_until` is set and in the future, return **423 Locked** (or 401 with a generic message — pick one and document it; 401 leaks less, 423 is more usable for a single-operator tool. Default to 401 with a generic "invalid credentials or account locked" so the endpoint does not confirm which usernames exist).
   - On failure: increment `failed_login_attempts`, set `last_failed_login_at`. At 5 consecutive failures set `locked_until = now + 15 minutes`. Log `auth.login_locked` via R9's audit path.
   - On success: reset the counter and clear `locked_until`.
3. **Per-IP backoff** in addition to per-username, so a spray across usernames is also slowed: an in-process `dict[ip, (count, window_start)]` with a 60-second window and a small `asyncio.sleep` backoff after 10 failures. Document that this is process-local — acceptable for the single systemd instance in `technical_decisions.md` §2, and it should move to the DB if the app is ever run multi-worker.
4. Add an unlock path to R4's script: `scripts/create_user.py --unlock <username>`.

**Tests** (`backend/tests/test_login_throttling.py`): 5 wrong passwords locks the account; a correct password during lockout is still rejected; the lock expires; a successful login resets the counter; each failure produces an audit row; the response does not distinguish "locked" from "wrong password".

**Done when:** brute force is both slowed and visible in the audit trail.

---

## R12 — Route every job status change through the state machine

**Closes:** H3 · **Depends on:** R11 · **Size:** 1.5h

`validate_transition` / `can_transition` / `is_terminal_state` are called only from `jobs/__init__.py` re-exports and `test_state_machine.py`. The 296-line test file verifies a safety property that nothing in the running system enforces.

**Idempotency check:** `grep -n "job.status = " backend/app/jobs/engine.py backend/app/api/discovery.py` returns no direct assignments outside the transition helper.

**Implementation:**
1. Add to `backend/app/jobs/engine.py`:
   ```python
   async def transition(db, job, next_state, *, reason=None, allow_same=False) -> Job
   ```
   It calls `validate_transition(job.status, next_state)` first and raises `StateTransitionError` on rejection; on success it assigns the status, stamps `completed_at` for terminal states, and returns the job. One place, one rule.
2. Replace every direct assignment:
   - `engine.py:140` `advance_step`, `:228` `fail_job`, `:295` `cancel_job` — all currently assign `job.status` directly with ad-hoc terminal checks.
   - `backend/app/api/discovery.py:376-380` and every step-status assignment in `run_infrastructure_discovery`.
3. Add the equivalent for `JobStep` status if the transition table covers step states; if it does not, add a minimal step transition table rather than leaving steps unguarded.
4. `JobStatus` transitions and `PromotionState` transitions are different tables — make `transition()` select the right one from `job.job_type`, and fail loudly on an unknown type rather than defaulting to permissive.

**Tests** (`backend/tests/test_job_transition_enforcement.py`): an invalid transition raises and **does not persist**; `fail_job` from a terminal state raises rather than silently overwriting; a discovery run drives the job through only valid transitions; the existing `test_state_machine.py` still passes unchanged.

**Done when:** the transition table is load-bearing. Do this before Phase 7's promotion executor is written against the loose API.

---

## R19 — Route the connectivity check through the AWS client factory

**Closes:** M8 · **Depends on:** R8, R20 · **Size:** 45m

`workspace.py:97-202` builds its own `boto3.Session` and clients, duplicating `aws_client.py` and skipping its region guard and its `connect_timeout=5 / read_timeout=15`. With absent credentials the endpoint can hang on default botocore timeouts while holding the request.

**Idempotency check:** `grep -n "boto3.Session\|boto3.client" backend/app/api/workspace.py` returns nothing.

**Implementation:**
1. Rewrite `check_aws_connectivity` (`workspace.py:97`) to call `get_client()` from `app.services.aws_client` for each probed service. Region comes from the workspace config per R8.
2. `check_aws_connectivity` is sync and called from an async endpoint (`:277`). Either make it async or dispatch it with `run_in_executor` so a slow AWS response cannot block the event loop.
3. **Narrow the exception handling.** `except (ClientError, BotoCoreError, Exception)` appears six times in `workspace.py` and once at `alb_discovery.py:49`. The trailing `Exception` makes the tuple meaningless and swallows genuine bugs. Catch `ClientError` and `BotoCoreError` explicitly; let everything else propagate to the caller's `fail_job` handler.
4. Report per-service results — a missing `rds:DescribeDBInstances` should show RDS as unavailable while EC2 shows healthy, not fail the whole check.

**Tests** (extend `backend/tests/test_workspace_api.py`): the endpoint uses the factory (assert via patching `app.services.aws_client.get_client`); a mismatched region is reported, not raised as a 500; a permission gap on one service leaves the others reporting healthy; a `TypeError` raised inside the probe is **not** swallowed.

**Done when:** one code path constructs AWS clients.

---

## R23 — Return JSON for unmatched `/api/*` paths

**Closes:** L9 · **Depends on:** R3 · **Size:** 20m

`StaticFiles` mounted at `/` (`main.py:53`) means a typo'd or removed API path returns an HTML 404, which breaks the frontend's `fetch` wrapper error handling.

**Idempotency check:** `GET /api/does-not-exist` returns `content-type: application/json`.

**Implementation:**
1. In `backend/app/main.py`, register a catch-all route (or an exception handler / middleware) that returns `JSONResponse({"detail": "Not Found"}, 404)` for any unmatched path beginning with `/api/`, evaluated **before** the `StaticFiles` mount.
2. Leave non-`/api/` 404s to `StaticFiles` so SPA-style routing still works.

**Tests:** unmatched `/api/*` returns JSON 404; `/nonexistent-page` still returns the static handler's response; `/api/health` unaffected.

---

# Wave 3

## R13 — Adopt PRD §9.8 as the canonical promotion state set

**Closes:** M1 · **Depends on:** R12 · **Size:** 2h

`state_machine.py:24-63` declares 17 invented "forward progression states" and files PRD §9.8's states below a comment reading *"High-level PRD §9.8 lifecycle / UI aliases"*. That is backwards — PRD §9.8 lists exactly 17 states the interface **must distinguish**, and they are normative.

**Idempotency check:** `PromotionState` contains exactly the 17 PRD states and no `SYNCING_DB`/`FILES_SYNCED`-style execution phases.

**Implementation:**
1. Redefine `PromotionState` as exactly PRD §9.8's 17: `draft`, `awaiting_scan`, `awaiting_approval`, `approved`, `queued`, `running`, `target_ready`, `awaiting_dns_submission`, `awaiting_external_dns`, `observing_dns`, `post_cutover_validation`, `failed`, `rollback_required`, `rolling_back`, `rolled_back`, `completed`, `cancelled`.
2. The deleted execution phases become **steps within `running`**. `get_promotion_steps` (`state_machine.py:456`) already does this correctly — its 17-step list maps cleanly onto PRD §9.8's numbered execution sequence. Keep it; make it the only home for execution phases.
3. Rebuild `ALLOWED_TRANSITIONS` over the new state set. Model the PRD's lifecycle: draft → awaiting_scan/awaiting_approval → approved → queued → running → target_ready → (dns states) → post_cutover_validation → completed, with failure and rollback edges added by R14.
4. Update `test_state_machine.py:87` (`test_every_forward_transition_in_17_state_machine`) to validate against the PRD list. **Write the expected states as a literal list copied from PRD §9.8**, not derived from the enum — otherwise the test agrees with the code rather than the requirement, which is exactly how this defect survived.
5. Add a docstring on `PromotionState` citing PRD §9.8 as the source, so a future edit knows it is normative.

**Tests:** the enum's members equal the PRD literal list exactly; every state the PRD names is reachable by some path from `draft`; `get_promotion_steps` still returns its 17 execution steps.

**Done when:** the UI can render every state PRD §9.8 requires it to distinguish. This must land before Phase 7 (Sprint 7).

---

## R14 — Tighten the rollback and completion edges

**Closes:** M2 · **Depends on:** R13 · **Size:** 1h

`ALLOWED_TRANSITIONS` currently grants `rolling_back` **and** `rolled_back` from essentially every state including `draft` (`:114-122`) and `awaiting_approval` (`:276-282`). A plan that never executed can be "rolled back", and any state can jump straight to `rolled_back` without passing through `rolling_back` — so the machine cannot guarantee rollback work actually ran.

**Idempotency check:** `validate_transition("draft", "rolled_back")` raises.

**Implementation:**
1. **Rollback entry only from states where mutations have occurred.** After R13's restructuring that means from `running` onward (once the executor has passed its first mutating step), plus `rollback_required` and `post_cutover_validation`. Not `draft`, not `awaiting_scan`, not `awaiting_approval`, not `approved`, not `queued`. Those states cancel; they do not roll back.
2. **`rolling_back` is the only path to `rolled_back`.** Remove every direct edge into `rolled_back`.
3. **Remove the direct-to-`completed` edges** — currently `running → completed` (`:305`) and `target_ready → completed` (`:314`) bypass `post_cutover_validation`. PRD §9.8: "A job must not enter `Completed` merely because files and a database were copied." The single exception is the documented dry-run path; give it an explicit named edge and a comment citing the dry-run requirement, so it reads as a deliberate carve-out rather than a hole.
4. **Fix the test that caused this.** `test_state_machine.py:117` `test_rollback_transitions_from_all_active_states` iterates all `ACTIVE_STATES` and requires both edges from each — the implementation satisfied it by making everything legal, which drained the table of its safety value. Replace with an explicit allow-list of states that may enter rollback, plus a companion test asserting the pre-mutation states **cannot**.

**Tests:** rollback from each pre-mutation state raises; rollback from each mutating state succeeds; `rolled_back` is unreachable except from `rolling_back`; `completed` is unreachable except via `post_cutover_validation` or the named dry-run edge.

**Done when:** the table encodes a safety property rather than permitting everything.

---

## R15 — Start the job runner and make discovery asynchronous

**Closes:** H2 · **Depends on:** R12, R8, R5 · **Size:** 2h

`backend/app/jobs/runner.py` is 496 lines with 10 passing tests and **none of it runs**. `main.py` has no `lifespan`. `discovery.py:705` calls `run_infrastructure_discovery` inline in the POST handler, so the request blocks for the whole run, the status endpoint is decorative, no heartbeat exists, and restart recovery never fires — which is why C4's stranded job stays stranded forever.

**Idempotency check:** `grep -n "lifespan" backend/app/main.py` matches, and `POST /api/discovery/infrastructure` returns **202** with a job ID before the work completes.

**Implementation:**
1. Add an `asynccontextmanager` `lifespan` to `backend/app/main.py` and pass it to `FastAPI(lifespan=...)`. On startup, in order:
   - `validate_runtime_secrets()` (move R6's call here).
   - Open a DB session and call `recover_stale_jobs_on_startup(db)` (`runner.py:116`) — this is what un-strands jobs left `running` by a crash.
   - Instantiate `JobRunner` (`runner.py:160`), `register_handler(JobType.DISCOVERY, <handler>)`, and `await runner.start()`.
   - Store the runner on `app.state` so tests and endpoints can reach it.
   On shutdown: `await runner.stop(timeout=10.0)`.
2. The discovery handler wraps `run_infrastructure_discovery(db, job_id)` with its own session — the runner's handler must not borrow a request-scoped session.
3. `backend/app/api/discovery.py:683` `trigger_infrastructure_discovery` — create the job with its steps and **return immediately** with `status_code=202` and the job ID. Delete the inline `await run_infrastructure_discovery(...)` call at `:705`. The runner picks the job up on its next poll.
4. `GET /discovery/infrastructure/status` becomes meaningful. `frontend/js/dashboard.js` already polls `/api/discovery/infrastructure/status` — verify it handles a `pending` job (job created, runner not yet started on it) without erroring, and that the UI shows progress rather than a spinner that never resolves.
5. Tests must not leak a background runner. Add a fixture that starts the app without the runner (or stops it deterministically); a stray polling loop across tests produces confusing intermittent failures.

**Tests** (`backend/tests/test_runner_lifespan.py`): app startup registers the discovery handler and starts the runner; `POST /discovery/infrastructure` returns 202 in well under the discovery duration; the job reaches `completed` via the runner; a job left `running` before startup is marked failed with a restart reason by `recover_stale_jobs_on_startup`; heartbeats advance during execution so `get_stale_jobs` has something to find; shutdown stops the runner cleanly.

**Done when:** PRD §11's "durable state, timeouts, heartbeats, cancellation" describes running behaviour, not dormant code.

---

## R16 — Replace free-form shell with a versioned script registry, and unblock the event loop

**Closes:** H5 · **Depends on:** R7 · **Size:** 2.5h

Two defects in `ssm_executor.py`. PRD §9.2: *"Use predefined SSM documents or tightly controlled command templates. Reject arbitrary shell input from users."* PRD §17: *"Use versioned, allow-listed scripts rather than arbitrary commands."*

**Idempotency check:** `send_command` has no parameter accepting a raw command string, and `poll_command` is `async def`.

**Implementation:**

*Part A — script registry:*
1. Create `scripts/` as a real versioned script directory (it currently holds only `.gitkeep`) plus `backend/app/services/script_registry.py`:
   - Each script has an ID, a filename, a semver version string, a declared parameter schema, and a SHA-256 of its content computed at load.
   - `get_script(script_id) -> Script` raises on an unknown ID. The registry is the allow-list; there is no path to run something not in it.
2. Change the signature at `ssm_executor.py:186` from `send_command(instance_id, command: str, ...)` to `send_command(instance_id, script_id: str, parameters: dict, ...)`:
   - Look up the script, validate `parameters` against its declared schema (names, types, required-ness) — reject unknown keys.
   - **Shell-quote every parameter value** with `shlex.quote` before interpolation. Reject values containing NUL bytes or newlines.
   - Record `script_id`, `version`, and content hash in the audit entry for the invocation, so an auditor can tell exactly what ran.
3. This is also the correct foundation for `implementation_plan.md` §3.2's `discover_wordpress.sh` in Sprint 4 — every Phase 3–7 caller will be written against this signature, which is the reason to fix it now rather than later.
4. Nothing currently calls `send_command` with user input, so this is not live-exploitable today; the API shape is the defect.

*Part B — non-blocking polling:*
5. `poll_command` uses blocking `time.sleep()` at `:311` and `:386`. Called from FastAPI or the asyncio runner this freezes the entire event loop for up to `timeout_seconds` (default 300), stalling every request and every heartbeat — which would then make healthy jobs look stale to `get_stale_jobs`.
6. Convert `poll_command` to `async def` with `await asyncio.sleep(...)`, and make the boto3 calls non-blocking via `asyncio.get_running_loop().run_in_executor(None, ...)`. Update all callers.

**Tests** (extend `backend/tests/test_ssm_executor.py`): an unknown `script_id` raises; a parameter containing `; rm -rf /` is quoted and cannot break out; unknown parameter keys are rejected; the audit entry records script ID, version, and hash; `poll_command` yields control (assert a concurrent coroutine makes progress during a simulated 3-second poll); the timeout still fires; R7's redaction still applies to the returned output.

**Done when:** there is no code path from a caller to an arbitrary shell string.

---

## R17 — Report permission gaps as data, not as step failure

**Closes:** M7 · **Depends on:** R11, R8 · **Size:** 1.5h

`discovery.py:546-559` marks `enumerate_albs` FAILED whenever `permission_gaps` is non-empty — and gaps include `describe_listener_certificates` (`alb_discovery.py:266-271`). So a missing `elasticloadbalancing:DescribeListenerCertificates` fails the whole run even though ALBs, listeners, rules, and target groups all succeeded. PRD §9.1: *"Report missing permissions without discarding successful discovery results."* The results are kept; the run is mis-reported.

**Idempotency check:** a discovery run whose only problem is a permission gap ends with job status `completed` and a populated gap list.

**Implementation:**
1. New Alembic revision adding `permission_gaps_json: Text, nullable` to `jobs`. (Alternatively a `job_permission_gaps` table; the JSON column is sufficient for a single-operator tool and simpler to render.)
2. Introduce a third step outcome distinct from completed/failed — either `StepStatus.COMPLETED` with a populated gap list on the job, or a `completed_with_gaps` status. **Prefer the former**: keep the status vocabulary small (R11 just shrank it) and treat gaps as first-class job data.
3. `discovery.py:546-559` — a permission gap no longer sets `step.status = FAILED`. It appends to the job's gap list, records the affected AWS action and resource in `step.log_output`, and lets the step complete. A step fails only when it produced **no** usable result.
4. Each gap entry records: AWS service, API action, error code, resource ARN where known, and the IAM action string to add. **This is exactly the output Task 20 was supposed to produce for the management EC2's instance-role policy** (R27, Sprint 9) — make it copy-pasteable into an IAM policy document.
5. Surface gaps in `DiscoveryJobResponse` and render them in the UI as a distinct warning band, not an error.
6. This will almost certainly fire on the first real run in R27, when local CLI credentials will not cover every call — that is the intended behaviour, not a failure.

**Tests** (extend `backend/tests/test_discovery_api.py`): a run where only `describe_listener_certificates` is denied ends `completed` with one gap recorded and all ALB/listener/rule/TG records persisted; a run where `describe_load_balancers` itself is denied marks the step failed **and** preserves the previous ALB inventory (PRD §11 — the existing partial-failure tests at `:341`, `:424`, `:731`, `:802` already cover this and must still pass); gaps from multiple services accumulate.

**Done when:** an operator can read the gap list and write the IAM policy from it.

---

# Wave 4

## R24 — Normalize the package layout and remove the dual-import boilerplate

**Closes:** L4 · **Depends on:** R15, R17 (in practice: all code tasks) · **Size:** 1h
**⚠ Exclusive — run with no other task in flight.** It touches ~15 modules and will conflict with anything concurrent.

The `try: from app... except ImportError: from backend.app...` block appears in ~15 modules, but `aws_client.py`, `ec2_discovery.py`, `alb_discovery.py`, `rds_discovery.py`, and `ssm_executor.py` use plain `from app...`. Inconsistent, and the fallback path is untested — roughly 45 lines of boilerplate protecting a branch nothing exercises.

**Idempotency check:** `grep -rn "except ImportError" backend/app/ | wc -l` returns 0.

**Implementation:**
1. Fix the root cause: set `pythonpath = ["."]` (or `["backend"]`, matching how pytest is invoked) in `backend/pyproject.toml` under `[tool.pytest.ini_options]`, so `app.*` resolves from every invocation path.
2. Delete every `try/except ImportError` import block, keeping the `from app...` form.
3. Also fix `backend/app/api/__init__.py`, whose nested fallbacks silently set routers to `None` on import failure — a real import error there currently produces a confusing `None`-router crash at mount time instead of a traceback.
4. Verify all three invocation styles still work: `cd backend && python -m pytest`, `cd backend && uvicorn app.main:app`, and whatever the deploy path in `technical_decisions.md` §9 will use.

**Tests:** the full existing suite, unchanged, run from `backend/`. No new tests — this is behaviour-preserving.

**Done when:** one import style, ~45 fewer lines, suite green.

---

## R25 — Database-level append-only enforcement on the audit table *(deferred → Sprint 8)*

**Closes:** L7 · **Depends on:** — · **Status:** **DEFERRED**

`AuditEntry` append-only is enforced only by convention: a docstring at `backend/app/models/audit.py:14-18` plus no exposed update path. There is no DB constraint or trigger.

`implementation_plan.md` §8.3 and `development_plan.md` Milestone 3.3 both schedule this for Phase 8, and `sprint_plan.md` places it in **Sprint 8** (security hardening). It is recorded here so the finding is not lost between documents.

**When it runs (Sprint 8):** add SQLite `BEFORE UPDATE` and `BEFORE DELETE` triggers on `audit_entries` that `RAISE(ABORT, ...)`, via an Alembic revision. Test that a raw `UPDATE`/`DELETE` through the engine raises, not merely that the ORM exposes no method.

**Action now:** none beyond confirming it appears in Sprint 8's scope in `sprint_plan.md`.

---

## R26 — Empty `scripts/`, `deploy/`, `docs/` directories

**Closes:** L10 · **Depends on:** R4, R16 · **Status:** Tracking only

All three contain just `.gitkeep` — expected per `sprint1.md`'s own deferral table, listed by the reviewer for Sprint 2 tracking.

**Resolution by owner:**
| Directory | Filled by |
|---|---|
| `scripts/` | **R4** (`create_user.py`) and **R16** (versioned script registry) — closed within this sprint |
| `deploy/` | Sprint 9 (`wpfleet.service`, `deploy.sh` — needs a live host) |
| `docs/` | Sprint 3 (`docs/wireframes/`) and Sprint 9 (`docs/ec2-setup.md`) |

**Action:** verify after R4 and R16 that `scripts/` is no longer empty; confirm the other two are scheduled in `sprint_plan.md`. No code change.

---

## R27 — Real read-only AWS discovery run *(deferred → Sprint 9)*

**Closes:** C2 (execution half) · **Depends on:** R5, R7, R8, R15, R17 · **Status:** **DEFERRED**

Sprint 1's headline deliverable — the read-only discovery run against the real AWS account — was never executed. Both databases are entirely empty; `test_sprint1_closeout.py` is fully mocked. The tracking-record half of this finding is closed by **R2**.

Per `sprint_plan.md`, all real-AWS contact is concentrated in **Sprint 9**. Note the trade-off the reviewer flagged: this is "the single highest-information action available", and deferring it means Sprints 4–8 validate parsers against assumed infrastructure shapes. `sprint_plan.md` accepts that explicitly and reserves schedule buffer against Sprint 9.

**When it runs (Sprint 9):**
1. Confirm the workspace region is `us-west-2` and that R8's authority change is in effect.
2. Run infrastructure discovery read-only against the real account.
3. Record into `backend/tests/RESULTS.md` **and** `technical_decisions.md` §6: actual instance count, ALB names and ARNs, RDS endpoints, SSM agent status per instance, and every `AccessDenied` code — the last of which R17 now emits as a copy-pasteable IAM action list.
4. Flag every mismatch against `technical_decisions.md` §6's assumptions: ~65 sites, ~5 instances, `proddb.qiaws.edu`, mixed hardening, SSM agent status "Unknown — first thing to verify".
5. Resolve PRD §16.2's open items while in the console: account ID, dev/prod ALB identification, S3 backup bucket name.

**Action now:** none. R2 has corrected the records so Sprint 2 does not inherit the false premise.

---

## R28 — Sprint 2 close-out

**Depends on:** R10, R14, R16, R24 (all non-deferred tasks) · **Size:** 45m

**Idempotency check:** RESULTS.md contains a row tagged "Sprint 2 close-out" with full-suite totals.

**Implementation:**
1. Run the full suite and capture totals: `cd backend && python -m pytest -q`. Expect materially more than the 333 baseline.
2. **Re-run the reviewer's own probes** — a passing suite is not proof the reported defects are gone:
   - `GET /api/audit`, `/api/audit/export?format=csv`, `/api/workspace/config` (GET and PUT), `/api/instances`, `/api/instances/stats`, `/api/discovery/infrastructure/jobs` with **no** credentials → all must return 401 (C1).
   - Feed the seven-row leak table from the C3 finding through `redact_secrets` → no secret survives.
   - Set the workspace region to `us-east-1` with env `us-west-2`, trigger discovery → failed job with a populated `error_message`, no job left `running` (C4).
   - Log in with a valid user → an `auth.login` audit row exists that no test wrote (H1).
   - `POST /api/discovery/infrastructure` → 202 returned before the run finishes (H2).
3. Append a Sprint 2 summary row to `backend/tests/RESULTS.md`: findings closed, findings deferred (C2→Sprint 9, L7→Sprint 8), total tests, total passing, anything carried forward.
4. Update `status.md` with a Sprint 2 task table mirroring this file's task IDs and statuses.
5. Confirm `sprint_plan.md`'s Sprint 2 exit criteria are all met before declaring the sprint done.

**Done when:** every finding is closed or explicitly deferred with a named sprint, and the deferrals are visible in `sprint_plan.md`.

---

## Deferred summary

| Finding | Task | Deferred to | Why |
|---|---|---|---|
| C2 (real AWS run) | R27 | Sprint 9 | All real-account contact is concentrated at the end of the project by decision (`sprint_plan.md`) |
| L7 (audit DB constraint) | R25 | Sprint 8 | Already scheduled there by `implementation_plan.md` §8.3 and `development_plan.md` Milestone 3.3 |

Everything else — C1, C3, C4, H1–H5, M1–M10, L1–L6, L8–L10 — closes inside Sprint 2.
