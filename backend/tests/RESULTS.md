# Test Results Log

| Date | Task | Command | Passed | Failed | Notes |
|---|---|---|---|---|---|
| 2026-08-14 | Task 1 | pytest tests/test_health.py -v | 2 | 0 | Repo scaffold and health check endpoint verified |
| 2026-08-14 | Task 2 | pytest tests/test_database.py -v | 8 | 0 | Database engine, WAL mode, session factory, Base, and settings verified |
| 2026-08-14 | Task 11 | pytest tests/test_frontend_mount.py -v | 9 | 0 | Frontend skeleton, hash router, components, static mount |
| 2026-08-14 | Task 5 | pytest tests/test_security.py -v | 10 | 0 | Bcrypt password hashing, PyJWT HS256 access token encode/decode/expiration, and PyOTP TOTP MFA verified |
| 2026-08-14 | Task 3 | pytest tests/test_models.py -v | 10 | 0 | SQLAlchemy 2.0 models, table metadata, FK relationships, uniqueness constraints, UTC timestamps, and default values verified |
| 2026-08-14 | Task 13 | pytest tests/test_aws_client.py -v | 30 | 0 | AWS client factory, region boundary, permission gap handling |
| 2026-08-14 | Task 16 | pytest tests/test_rds_discovery.py -v | 45 | 0 | RDS metadata discovery, role classification, read-only connection guard |
| 2026-08-14 | Task 6 | pytest tests/test_auth_api.py -v | 21 | 0 | Auth API login, MFA challenge/verify, /me, password change |
| 2026-08-14 | Task 8 | pytest tests/test_state_machine.py tests/test_job_engine.py -v | 25 | 0 | Promotion 17-state machine & job engine CRUD/lifecycle |
| 2026-08-14 | Task 17 | pytest tests/test_ssm_executor.py -v | 23 | 0 | SSM RunShellScript executor, secret redaction, S3 large output |
| 2026-08-14 | Task 4 | pytest tests/test_migrations.py -v | 6 | 0 | Alembic migrations upgrade/downgrade/idempotency |
| 2026-08-14 | Task 15 | pytest tests/test_alb_discovery.py -v | 13 | 0 | ALB, listener, rule, target group & target health discovery |
| 2026-08-14 | Task 14 | pytest tests/test_ec2_discovery.py -v | 36 | 0 | EC2 + SSM discovery, role classification heuristic, merge logic |
| 2026-08-14 | Task 10 | pytest tests/test_workspace_api.py -v | 27 | 0 | Workspace config GET/PUT validation and connectivity endpoint |
| 2026-08-14 | Task 7 | pytest tests/test_audit.py -v | 14 | 0 | Audit logging, query, JSON/CSV export, immutability |
| 2026-08-14 | Task 9 | pytest tests/test_job_runner.py -v | 10 | 0 | Asyncio job runner, heartbeats, exception handling, restart recovery |
| 2026-08-14 | Task 18 | pytest tests/test_discovery_api.py -v | 13 | 0 | Discovery orchestration API, multi-step job pipeline, partial-failure handling |
| 2026-08-14 | Task 12 | pytest tests/test_week1_checkpoint.py -v | 8 | 0 | Week 1 checkpoint: full auth, workspace, job, and audit lifecycle verified |
| 2026-08-14 | Task 19 | pytest tests/test_instance_ui.py -v | 16 | 0 | Instances dashboard UI, confirmation API/modal, discovery button |
| 2026-08-14 | Task 20 | pytest tests/test_sprint1_closeout.py -v | 7 | 0 | Sprint 1 close-out: Full suite verification & end-to-end discovery lifecycle |
