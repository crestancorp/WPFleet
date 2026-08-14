# WPFleet — Sprint 1 Code Review & Feedback

**Reviewed:** 2026-08-14
**Scope:** All code produced against `sprint1.md` Tasks 1–20, checked against `Product-Requirements-Document.md`, `development_plan.md`, `implementation_plan.md`, and `technical_decisions.md`.
**Method:** Full read of `backend/app/**`, `frontend/**`, `backend/alembic/**`, and the test suite; independent execution of the suite; targeted runtime probes to confirm or refute suspected defects; inspection of both SQLite databases for evidence of the required real-AWS run.

---

## 1. Verdict

**Sprint 1 is substantially complete in code, but not complete against its own definition of done.**

What is genuinely good:

- **The test suite is real and it passes.** I ran `python -m pytest -q` from `backend/` and got **333 passed, 0 failed in 113s** — matching the count claimed in `backend/tests/RESULTS.md` and `status.md`. The numbers were not inflated.
- The partial-failure discovery tests (`test_discovery_api.py:341`, `:424`, `:731`, `:802`) are properly constructed and genuinely verify PRD §11's "a failed discovery run must not erase the last known valid inventory."
- The proposed→confirmed merge, terminated-instance marking, and role-heuristic behaviour are correct and well tested. I probed `classify_intended_role` with adversarial inputs (`masterclass-site`, `demo-live`, conflicting tags) and it correctly returns `unknown` rather than guessing.
- Module structure, docstrings, and separation of concerns match `implementation_plan.md` closely.

What blocks calling it done:

- **Every API endpoint except `/api/auth/*` is completely unauthenticated** (C1).
- **The sprint's headline deliverable — the read-only discovery run against the real AWS account — was never performed** (C2). Both databases are entirely empty.
- **Secret redaction, which the sprint itself identifies as the highest-risk code in the sprint, leaks 5 of 7 realistic secret shapes**, including two categories PRD §10 names explicitly (C3).
- **A workspace/env region mismatch crashes discovery and strands the job in `running` forever** (C4).

Note on schedule: Sprint 1 was planned for Aug 14–28 and every task completed on Aug 14. There are ~14 days of sprint budget left. None of the findings below need to be traded off against the calendar.

---

## 2. Critical — fix before any Sprint 2 work

### C1. Every non-auth API endpoint is unauthenticated

`get_current_user` is defined in `backend/app/api/auth.py:121` and exported from `backend/app/api/__init__.py`, but it is **never used as a dependency outside `auth.py` itself**. No router applies it.

Confirmed by direct request against the app with no credentials:

```
GET  /api/audit                          -> 200  NO AUTH REQUIRED
GET  /api/audit/export?format=csv        -> 200  NO AUTH REQUIRED
GET  /api/workspace/config               -> 200  NO AUTH REQUIRED
PUT  /api/workspace/config               -> 200  NO AUTH REQUIRED   (persisted a row)
GET  /api/instances                      -> 200  NO AUTH REQUIRED
GET  /api/instances/stats                -> 200  NO AUTH REQUIRED
GET  /api/discovery/infrastructure/jobs  -> 200  NO AUTH REQUIRED
GET  /api/auth/me                        -> 401  blocked
```

The `PUT` genuinely wrote to `backend/wpfleet.db` (I removed the row afterwards). So an unauthenticated caller can today: read the entire audit log, export it, rewrite the AWS account ID and region, trigger AWS discovery jobs, and override operator classifications on any instance.

This contradicts PRD §10 ("Implement role-based access control", "Maintain audit records for every privileged operation and mapping override") and undercuts the entire point of Tasks 5/6.

The frontend is not the problem — `frontend/js/api.js:97` correctly attaches the bearer token. The server simply never checks it.

**Fix:** add `dependencies=[Depends(get_current_user)]` at the router include site in `backend/app/main.py:25-42` for audit/workspace/discovery/instances, or per-router in each module. Mutating endpoints (`PUT /workspace/config`, `PUT /instances/{id}/confirm`, `POST /discovery/infrastructure`) should additionally take the `User` object so the actor is real — see H1. Add a test that asserts 401 without a token for at least one endpoint per router, so this cannot regress silently.

---

### C2. The real-AWS discovery run (Task 20) was never executed

`sprint1.md` Task 20 requires:

> 2. Point discovery at the real AWS account (`us-west-2`, your local CLI credentials) and run it read-only. **This is the first contact with real QI infrastructure** — it doubles as an early check on which read permissions you actually have…
> 4. Note anything real discovery reveals against the assumptions in technical_decisions.md §6 (instance count, ALB names, RDS endpoint) and flag mismatches.

Neither happened. Evidence:

| Table | `wpfleet.db` | `backend/wpfleet.db` |
|---|---|---|
| `users` | 0 | 0 |
| `audit_entries` | 0 | 0 |
| `ec2_instances` | 0 | 0 |
| `albs` | 0 | 0 |
| `rds_instances` | 0 | 0 |
| `jobs` | 0 | 0 |

Every table in both databases is empty. `backend/tests/test_sprint1_closeout.py` is fully mocked (`MagicMock` + `patch("app.api.discovery.get_client", ...)` at lines 404, 535, 576, 729, 788, 834). It is a good test, but it is not the thing Task 20 asked for. No mismatch notes against `technical_decisions.md` §6 exist anywhere in the repo.

This matters more than a missed checkbox, because `technical_decisions.md` §8 is explicit:

> **Integration tests** — Dry-run against real AWS (the real infrastructure IS the integration test)
> **Mocked AWS** — Not for launch — skip moto/localstack

The whole reason the sprint deferred the management EC2 was to get real-AWS validation earlier, from the laptop. That validation is the deliverable that got dropped. Everything downstream — the IAM policy for the management EC2, the ~65-sites/~5-instances assumption, the `proddb.qiaws.edu` endpoint, and whether SSM Agent is even installed (listed as "Unknown — first thing to verify" in §6) — is still unverified.

`status.md` and `RESULTS.md` both record Task 20 as complete. They should not, and this discrepancy is worth correcting in the tracking files so Sprint 2 doesn't inherit a false premise.

**Fix:** run it. It is a read-only run, it is cheap, and it is the single highest-information action available right now. Record the actual instance count, ALB names, RDS endpoints, SSM agent status per instance, and any `AccessDenied` codes into `technical_decisions.md` §6 and `RESULTS.md`. Note that C4 will bite you if your workspace region differs from `AWS_REGION`, and C1 means the run needs no login.

---

### C3. Secret redaction misses most real-world secret shapes

`backend/app/services/ssm_executor.py:23-49` implements exactly the four patterns `sprint1.md` Task 17 listed. But PRD §10 requires:

> Never log **credentials, cookies**, WordPress salts, authorization headers, or **database connection strings**.

Cookies and database connection strings have no pattern at all. I ran `redact_secrets` over realistic SSM output:

| Input | Result |
|---|---|
| `define('DB_PASSWORD', 'Sup3rS3cret');` | redacted |
| `Authorization: Bearer eyJhbGciOi...` | redacted |
| `Set-Cookie: wordpress_logged_in_abc=admin%7C1234%7Cdeadbeef; path=/` | **LEAKED** |
| `mysql://wpuser:Sup3rS3cret@prod-db...rds.amazonaws.com:3306/wp` | **LEAKED** |
| `mysql -uwp -pSup3rS3cret wordpress_db` | **LEAKED** |
| `MYSQL_PWD=Sup3rS3cret mysqldump wordpress` | **LEAKED** |
| `AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY` | **LEAKED** |

Five of seven leak. The `mysql -p<pass>` and `MYSQL_PWD=` forms matter specifically because `implementation_plan.md` §6.1 describes backup scripts invoking `mysqldump` — those are the exact command lines that will flow through this redactor in Phase 6. `--password=` is covered; `-p` (no `=`, no space) is not.

`test_ssm_executor.py` has six redaction tests and they all pass, because they only test the four patterns that were implemented. The tests confirm the spec; the spec was narrower than the PRD.

**Fix:** add patterns for cookie headers (`Set-Cookie:`, `Cookie:`), URI-embedded credentials (`scheme://user:pass@host`), `-p<value>` / `MYSQL_PWD=`, and AWS key material (`AKIA[0-9A-Z]{16}`, `aws_secret_access_key=`). Then invert the test strategy: instead of asserting each known pattern redacts, seed a fixture of ~20 realistic secret-bearing lines and assert **no known secret literal survives** in the output. That test fails loudly when a new leak class appears, which the current per-pattern tests cannot do.

---

### C4. Workspace/env region mismatch crashes discovery and strands the job

Two independent sources of truth for the region:

- `backend/app/services/aws_client.py:108-115` validates `region_name` against `settings.AWS_REGION` (from `.env`).
- `backend/app/api/discovery.py:382-400` resolves the region from the `WorkspaceConfig` **database row**, then passes it into `get_client()`.

If an operator sets the workspace region via `PUT /api/workspace/config` to anything other than the env value, every client construction raises `RegionBoundaryError`. And because the job is marked `RUNNING` and committed at `discovery.py:376-380` — *before* the clients are built at `:393-400` — the exception escapes the endpoint entirely, outside every `try` block.

Verified repro (workspace region `us-east-1`, env `us-west-2`):

```
pipeline RAISED RegionBoundaryError: Requested AWS region 'us-east-1' violates
  region boundary guard. Workspace is configured for 'us-west-2'.
job status after crash = 'running', error_message = None
step statuses = [('enumerate_ec2','pending'), ('check_ssm','pending'),
                 ('enumerate_albs','pending'), ('enumerate_rds','pending'),
                 ('reconcile','pending')]
```

The HTTP request 500s, and the job sits in `running` with a null error and all steps `pending` — permanently, since nothing calls `recover_stale_jobs_on_startup` (see H2). This violates PRD §11 on two counts: "partial failures must identify the resource, site, hostname, or step that failed", and durable state for long-running operations.

Note this is not a hypothetical: `PUT /api/workspace/config` accepts and persists any syntactically valid region, and Task 10's own test asserts region updates persist. The setup UI at `frontend/pages/setup.html` exposes the field.

**Fix:** pick one authority. The PRD says workspace ("Require exactly one AWS account ID and one AWS region per workspace", §9.1), so `WorkspaceConfig` should win and `settings.AWS_REGION` should be the bootstrap default only. Have `get_client` read the effective workspace region rather than compare against env. Separately, wrap the client-construction block in `run_infrastructure_discovery` in try/except that calls `fail_job(...)` so no exception path can leave a job in `running`.

---

## 3. High

### H1. No authentication event is ever audited

`backend/app/api/auth.py` never imports or calls `log_audit`. Successful login, failed login, MFA setup, MFA enable, and password change all write nothing to the audit trail. PRD §10 requires audit records for every privileged operation; authentication is the canonical one.

The Week 1 checkpoint was supposed to catch this. `sprint1.md` Task 12: *"Confirm the audit log recorded the login."* But `backend/tests/test_week1_checkpoint.py:169-178` writes the audit row **itself**, immediately after the login call:

```python
# Record audit log for admin login
await log_audit(db=db_session, actor="admin_checkpoint", action="auth.login", ...)
```

then asserts at `:316` that `"auth.login"` is present. The test is self-fulfilling — it proves `log_audit` works, not that login is audited. This is the one place in the suite where a test creates the very condition it verifies, and it hid a real gap.

**Fix:** call `log_audit` from `login`, `mfa_verify`, `mfa_enable`, and `change_password`, including failed attempts with the client IP. Rewrite the checkpoint assertion to log in and *then* query the audit table without writing to it first.

### H2. The job runner is built but never started

`backend/app/jobs/runner.py` implements polling, heartbeats, concurrency limits, exception→fail+audit, and restart recovery — 496 lines, 10 passing tests. **None of it runs.** `backend/app/main.py` has no `lifespan` or startup hook; `JobRunner` and `recover_stale_jobs_on_startup` are referenced only in `backend/app/jobs/__init__.py` exports and in tests.

Instead, `backend/app/api/discovery.py:705` calls `run_infrastructure_discovery(...)` inline in the POST handler. Consequences:

- The HTTP request blocks for the entire discovery duration; against ~5 real instances plus ALB/TG/health calls this will be slow, and there is no timeout.
- `GET /discovery/infrastructure/status` is decorative — the POST doesn't return until the work is finished.
- No heartbeat task, so `get_stale_jobs` has nothing to find.
- Restart recovery never runs, so C4's stranded job stays stranded forever.

PRD §11: "All long-running operations must have durable state… Jobs must have timeouts, heartbeats, retry limits, and cancellation behavior."

**Fix:** add a FastAPI `lifespan` that calls `recover_stale_jobs_on_startup`, registers a `discovery` handler, and starts the runner. Change the POST endpoint to create the job and return `202` immediately, letting the runner dispatch it. The status endpoint then becomes meaningful and the UI can poll it.

### H3. The state machine is not wired to the job engine

`validate_transition` / `can_transition` / `is_terminal_state` are called **only from `backend/app/jobs/__init__.py` re-exports and `test_state_machine.py`**. `advance_step` (`engine.py:140`), `fail_job` (`:228`), and `cancel_job` (`:295`) assign `job.status` directly with only ad-hoc terminal checks. `run_infrastructure_discovery` assigns statuses directly too.

So the safety property the 296-line test file verifies is not enforced anywhere in the running system. Task 8 built the table; nothing consults it. This is exactly the risk PRD §15 flags around the state machine, and it will matter enormously when Phase 7's promotion executor lands.

**Fix:** route every status change through a single `transition(job, next_state)` helper that calls `validate_transition` first and raises otherwise. Do it now, while there is one job type, rather than after the promotion executor is written against the loose API.

### H4. There is no way to create the first user

No seed script, no bootstrap endpoint, no CLI, no fixture. `scripts/` contains only `.gitkeep`. The `users` table is empty in both databases. `frontend/pages/setup.html` is *workspace* setup, not account creation.

As shipped, `POST /api/auth/login` can never succeed, so the login flow cannot be exercised at all — which is consistent with the empty `audit_entries` table and confirms Task 12's manual walkthrough ("Start the app and walk through login → setup by hand") did not happen.

**Fix:** add `scripts/create_user.py` (username + password + optional role, hashes via `core.security.hash_password`), or a first-run bootstrap endpoint that is disabled once any user exists. Note this is currently masked by C1 — once auth is enforced, the app becomes completely unusable without it.

### H5. SSM executor accepts arbitrary shell strings, and blocks the event loop

`backend/app/services/ssm_executor.py:186` — `send_command(instance_id, command: str, ...)` passes the caller's string straight into `AWS-RunShellScript` `Parameters: {"commands": [command]}`. PRD §9.2 is unambiguous:

> Use predefined SSM documents or tightly controlled command templates.
> **Reject arbitrary shell input from users.**

Nothing in the current sprint calls it with user input, so this is not live-exploitable today. But the API shape invites it, and every Phase 3–7 caller will be written against this signature. PRD §10 also requires protection against command injection and restricting operations to "versioned, reviewed scripts."

Second issue in the same file: `poll_command` uses blocking `time.sleep()` at `:311` and `:386`. Called from FastAPI or the asyncio job runner, this freezes the entire event loop for up to `timeout_seconds` (default 300s) — stalling every other request and every heartbeat task, which would then make healthy jobs look stale.

**Fix:** change the signature to take a script identifier plus a validated parameter dict, with scripts loaded from a versioned `scripts/` directory and parameters shell-quoted — this also sets up `implementation_plan.md` §3.2's `discover_wordpress.sh` correctly. Convert `poll_command` to `async def` with `await asyncio.sleep(...)`, or run the executor via `run_in_executor`.

---

## 4. Medium

### M1. The promotion state set diverges from PRD §9.8

`backend/app/jobs/state_machine.py:24-63` declares its own 17 "forward progression states" (`draft, validating, validated, backing_up, backed_up, staging, staged, syncing_db, db_synced, syncing_files, files_synced, transforming_config, config_transformed, verifying, activating, activated, completed`) and then adds PRD §9.8's states below a comment reading *"High-level PRD §9.8 lifecycle / UI aliases."*

That has it backwards. PRD §9.8 lists exactly 17 states the interface **must distinguish**, and they are the normative set:

> Draft, Awaiting scan, Awaiting approval, Approved, Queued, Running, Target ready, Awaiting DNS request submission, Awaiting external DNS, Observing DNS propagation, Post-cutover validation, Failed, Rollback required, Rolling back, Rolled back, Completed, Cancelled

The implementation's 17 are internal execution phases — useful, but they are not "the 17-state promotion machine from PRD §9.8" that Task 8 asked for. `test_state_machine.py:87` (`test_every_forward_transition_in_17_state_machine`) validates the invented list, so the test agrees with the code rather than the PRD.

Not urgent while promotion is unbuilt, but it must be resolved before Phase 7 or the UI will not be able to render the states the PRD requires.

**Fix:** treat the PRD 17 as the canonical `PromotionState`, and model the execution phases as *steps* within `Running` (which is what `get_promotion_steps` at `:456` already does correctly — its 17-step list maps cleanly onto PRD §9.8's numbered execution sequence).

### M2. Rollback edges are too permissive

`ALLOWED_TRANSITIONS` grants `rolling_back` **and** `rolled_back` from essentially every state, including `draft` (`:114-122`) and `awaiting_approval` (`:276-282`). A plan that was never executed can be "rolled back", and any state can jump straight to `rolled_back` without passing through `rolling_back` — so the machine cannot guarantee that rollback work actually ran.

This is a direct consequence of the test `test_rollback_transitions_from_all_active_states` (`test_state_machine.py:117`) iterating over *all* `ACTIVE_STATES` and requiring both edges from each. The sprint asked for "rollback transitions correctly from any active state"; the implementation satisfied it by making everything legal, which drains the table of most of its safety value.

Also worth tightening: `running → completed` (`:305`) and `target_ready → completed` (`:314`) bypass `post_cutover_validation`, against PRD §9.8's "A job must not enter `Completed` merely because files and a database were copied."

**Fix:** restrict rollback entry to states where mutations have actually occurred (`backing_up` onward), require `rolling_back → rolled_back` as the only path to `rolled_back`, and remove the direct-to-`completed` edges except the documented dry-run one.

### M3. Default `SECRET_KEY` with no startup guard

`backend/app/config.py:7` defaults `SECRET_KEY` to `"dev-secret-key-change-in-production-min-32-chars"`. There is no `.env` in the repo, so this is the value in use right now, and JWTs are signed with a string that is in version control. Nothing fails or warns at startup.

PRD §10: "Store application secrets in an approved secrets manager."

**Fix:** minimum viable — refuse to start if `SECRET_KEY` is the default and the app is not in an explicit dev mode. Longer term, per PRD, source it from Secrets Manager on the management EC2.

### M4. Audit export timestamps carry no timezone marker

`DateTime(timezone=True)` does not preserve tzinfo on SQLite. I confirmed the round-trip: `log_audit` stores an aware UTC datetime, but reading it back yields `datetime(2026, 8, 14, 13, 10, 9, 673795)` with `tzinfo = None`. The value *is* UTC, and range filtering works correctly (`_normalize_datetime` at `core/audit.py:23` handles aware inputs properly — I tested UTC, naive, and IST-offset ranges, all correct).

The problem is only at the export boundary: `entry.timestamp.isoformat()` (`core/audit.py:170-174`, `:204-208`) emits `2026-08-14T13:10:09.673795` with no `Z` or offset. An auditor reading the CSV cannot tell what timezone that is. For an audit trail that is a real defect, if a small one.

**Fix:** attach `timezone.utc` on read (or in the export serializer) so exports emit `...+00:00`.

### M5. `JobStatus` has two success values with no normalization

`state_machine.py:66-77` defines both `COMPLETED = "completed"` and `SUCCEEDED = "succeeded"`; `StepStatus` likewise. Code writes `completed`; `sprint1.md` Task 18 specifies job status `succeeded`. Every consumer must now check both — `runner.py:412-418` and `:430` do, `engine.py:317` does not (so `cancel_job` will happily cancel a job that finished as `succeeded`... actually it checks both; but `advance_step`'s terminal guard at `:164-170` and `list_jobs(status="succeeded")` will silently return nothing for finished jobs).

**Fix:** delete one. `completed` is what the code actually writes.

### M6. ALB and RDS inventory never goes stale

`ec2_discovery.py:449-454` correctly marks instances missing from AWS results as `terminated` without deleting them. `alb_discovery.py` and `rds_discovery.py` have no equivalent — an ALB, target group, or RDS instance deleted in AWS stays in the inventory forever, with a stale `discovered_at`, and the UI shows it as current.

PRD §11: "Every inferred mapping must include evidence and freshness."

**Fix:** mirror the EC2 approach — mark absent records with a `stale`/`deleted` state and a timestamp rather than deleting.

### M7. A single permission gap fails the whole discovery job

`discovery.py:546-559` marks `enumerate_albs` FAILED if `permission_gaps` is non-empty — and gaps are collected from `describe_listener_certificates` too (`alb_discovery.py:266-271`). So a missing `elasticloadbalancing:DescribeListenerCertificates` fails the entire discovery run even though ALBs, listeners, rules, and target groups all succeeded.

PRD §9.1: "Report missing permissions without discarding successful discovery results." The results are kept (good), but the run is reported as a failure, which is the wrong signal — and this is likely to fire on your first real run in C2, when the local credentials almost certainly won't cover every call.

**Fix:** distinguish "step failed" from "step completed with permission gaps." Surface gaps as a first-class list on the job so the operator sees precisely which IAM actions to add — which is exactly the output Task 20 was supposed to produce for the management EC2's instance-role policy.

### M8. Connectivity check bypasses the AWS client factory

`workspace.py:97-202` builds its own `boto3.Session` and clients directly, duplicating `aws_client.py` and skipping its region boundary guard and its `connect_timeout=5 / read_timeout=15` config. With absent or misconfigured credentials, `GET /workspace/connectivity` can hang on default botocore timeouts while holding the request.

Task 10 specified a stub until Task 13 wired real boto3; it went straight to real calls without adopting the Task 13 factory.

Also `except (ClientError, BotoCoreError, Exception)` (six occurrences) — the `Exception` makes the tuple meaningless and swallows genuine bugs. Same pattern at `alb_discovery.py:49`.

**Fix:** route through `get_client()`; narrow the excepts.

### M9. The role heuristic exists twice with divergent keyword sets

`ec2_discovery.py:19-34` and `rds_discovery.py:26-41` implement the same classification with different vocabularies — RDS has `primary`, EC2 doesn't; EC2 has `developer`/`stg`, RDS doesn't; the two handle `nonprod` differently; and the tokenizers differ (`re.findall(r"[a-z0-9]+")` vs `re.split(r"[-_.\s/]+")`). The same `Environment` tag on an EC2 and an RDS instance can classify differently.

**Fix:** extract one `classify_intended_role(tags, name_hints)` into a shared module.

### M10. No login throttling or lockout

`POST /api/auth/login` has no rate limit, no failed-attempt counter, no lockout, and (per H1) no audit trail of failures. Brute force against a single-user deployment is unimpeded and invisible.

**Fix:** track failed attempts per username/IP with a backoff, and audit them.

---

## 5. Low / hygiene

| # | Finding |
|---|---|
| L1 | **Git was never initialized.** `sprint1.md`'s pre-Task-1 setup requires `git init`, a private GitHub repo, and a first commit; `technical_decisions.md` §9 makes push→pull→restart the deploy path. There is no `.git` directory and no commit history for 20 tasks of work. |
| L2 | `status.md` lists **Tasks 19 and 20 twice** — once `Completed` (lines 43-44) and once `Pending` (lines 45-46). |
| L3 | `RESULTS.md` is missing the **"manual verification" rows** the sprint requires for Tasks 11 and 19; both were substituted with automated tests (an improvement in itself, but the checklist items — SSM badge colours, JWT-not-in-localStorage via DevTools — weren't recorded). Checkpoint rows also omit the full-suite totals the sprint asked for. |
| L4 | The `try: from app... except ImportError: from backend.app...` dual-import block appears in ~15 modules, but `aws_client.py`, `ec2_discovery.py`, `alb_discovery.py`, `rds_discovery.py`, and `ssm_executor.py` use plain `from app...`. Inconsistent, and the fallback path is untested. Fixing the package layout (or `pythonpath` in `pyproject.toml`) removes ~45 lines of boilerplate. |
| L5 | Every router is **double-mounted** under `/api/*` and `/api/v1/*` (`main.py:25-42`), doubling the surface and duplicating OpenAPI operation IDs. Any auth dependency added for C1 must be added in both places. |
| L6 | `instances.py:338` hardcodes `actor = "operator"` in the confirmation audit entry. Once C1 lands, use the authenticated user. PRD §10 requires audit for "every privileged operation and mapping override" — an override attributed to a constant is not attribution. |
| L7 | `AuditEntry` append-only is enforced only by convention (docstring at `models/audit.py:14-18` + no exposed update path). There is no DB constraint or trigger. `implementation_plan.md` §8.3 and `development_plan.md` Milestone 3.3 schedule this for Phase 8 — noting it so it isn't lost. |
| L8 | `reconcile_infrastructure` reads `site.instance` (`discovery.py:293`) without eager-loading it. It works today only because all `EC2Instance` rows are loaded into the same session earlier at `:140-142`, satisfying the lazy load from the identity map — I verified this with a full ALB→listener→rule→TG→site graph and it does not raise. It will break if that ordering ever changes. Add `selectinload(WordPressSite.instance)` to make it explicit. |
| L9 | `StaticFiles` mounted at `/` (`main.py:53`) means unmatched `/api/*` paths return an HTML 404 rather than JSON. |
| L10 | `scripts/`, `deploy/`, `docs/` contain only `.gitkeep`. Expected per the sprint's deferral table — listed for Sprint 2 tracking. |

---

## 6. Alignment with the PRD and development plan

### Sprint 1 scope delivery

| Task | Delivered | Notes |
|---|---|---|
| 1–5 Scaffold, DB, models, migrations, security | Yes | Clean. 20 tables, migrations up/down/idempotent verified. |
| 6 Auth API | Partial | Endpoints work; no audit (H1), no bootstrap user (H4), no throttling (M10). |
| 7 Audit log | Partial | Core solid; nothing calls it from auth; export loses tz (M4). |
| 8 Job engine & state machine | Partial | Built and tested, but unwired (H3) and diverges from PRD §9.8 (M1, M2). |
| 9 Job runner | Built, not wired | H2. |
| 10 Workspace API | Yes | Bypasses the client factory (M8); region is a second source of truth (C4). |
| 11 Frontend skeleton | Yes | In-memory JWT and 401 redirect correct. Manual checklist not recorded (L3). |
| 12 Week 1 checkpoint | **No** | Manual login walkthrough not performed — no users, no audit rows exist. Test is self-fulfilling (H1). |
| 13 AWS client factory | Partial | Region guard uses the wrong authority (C4). |
| 14 EC2 + SSM discovery | Yes | Best-implemented module in the sprint. |
| 15 ALB discovery | Yes | No staleness marking (M6). |
| 16 RDS discovery | Yes | No-connection guard genuinely enforced and tested. |
| 17 SSM executor | Partial | Redaction gaps (C3), arbitrary shell input (H5), blocking sleep (H5). |
| 18 Discovery orchestration | Partial | Partial-failure handling is excellent; runs inline instead of via the runner (H2). |
| 19 Infrastructure dashboard UI | Yes | Badges correct. Manual checklist not recorded (L3). |
| 20 Sprint close-out | **No** | Real-AWS run not performed (C2). |

### Against `development_plan.md`

The original plan had **Week 1 = Aug 10–16** covering Phases 0–3, including Milestone 1.3 (WordPress discovery). `sprint1.md` explicitly rescoped to Aug 14–28 for Phases 0.2/1/2 only, deferring management-EC2 provisioning and Phase 3. That rescope is documented and reasonable.

Net position: the project is roughly **1.5–2 weeks behind `development_plan.md`'s original calendar**, with Phases 3–7 (WordPress discovery, topology/drift, scanning, backups, promotion engine) all still ahead of the Aug 31 target. Both `development_plan.md` ("the August 31 deadline is explicitly **not** a hard deadline") and `technical_decisions.md` §7 ("Build it right rather than cut corners") anticipate this, so it is not alarming — but Phase 7's promotion engine is by far the largest remaining piece, and H3/M1/M2 are its foundations. They should be fixed before it is built, not after.

The one non-negotiable in the plan is the dry-run gate before first live cutover. Nothing in Sprint 1 threatens it, but C2 means the first real-AWS contact has slipped to Sprint 2, which compresses the runway to that gate.

### Against PRD requirements

| PRD requirement | Status |
|---|---|
| §9.1 One account/region per workspace, reject outside boundary | Guard exists but keyed to env, not workspace (C4) |
| §9.1 Report missing permissions without discarding results | Results kept; run mis-reported as failed (M7) |
| §9.2 Reject arbitrary shell input | **Not met** (H5) |
| §9.2 Timeouts and output-size limits | Timeout yes; S3 large-output path implemented |
| §9.3 Never touch RDS credentials/connections | **Met**, explicitly guarded and tested |
| §9.8 17-state promotion model | Diverges (M1, M2) |
| §10 RBAC | **Not met** (C1) |
| §10 Never log credentials, cookies, salts, auth headers, DB connection strings | **Partially met** — salts and auth headers yes; cookies and connection strings no (C3) |
| §10 Audit every privileged operation and mapping override | Partially met — instance confirm yes (with constant actor, L6); auth no (H1) |
| §10 Store secrets in a secrets manager | Not met (M3) |
| §11 Failed discovery must not erase last known inventory | **Met**, well tested |
| §11 Durable state, heartbeats, timeouts, cancellation | Implemented but not running (H2); one path strands jobs (C4) |
| §11 Partial failures identify the failed step | Met for handled paths; not for C4 |

---

## 7. Recommended order of work

**Before starting Sprint 2 features:**

1. **C1** — enforce auth on all routers (~1 hour, including regression tests).
2. **H4** — add `scripts/create_user.py` (required to make C1 usable).
3. **C4** — make `WorkspaceConfig` the single region authority; wrap client construction so no path strands a job.
4. **C2** — run real read-only discovery against `us-west-2`. Record instance count, ALB names, RDS endpoints, SSM agent status, and every `AccessDenied` into `technical_decisions.md` §6 and `RESULTS.md`. **This is the highest-information action available and it unblocks the management-EC2 IAM policy.**
5. **C3** — extend redaction patterns; convert the redaction tests to the "no secret literal survives" form.
6. **H1** — audit auth events; de-fang the self-fulfilling checkpoint test.
7. **H2** — add the `lifespan` hook, start the runner, make discovery async via the runner.

**Before Phase 7 (promotion engine) work begins:**

8. **H3** — route all status changes through `validate_transition`.
9. **M1 / M2** — reconcile the state model with PRD §9.8 and tighten the rollback edges.
10. **H5** — replace the free-form `send_command` with a versioned-script + validated-parameters API; make polling non-blocking.

**Housekeeping, any time:** L1 (git init + first commit) is worth doing immediately — 20 tasks of work currently has no version history at all.
