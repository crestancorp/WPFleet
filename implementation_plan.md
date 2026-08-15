# WPFleet — Implementation Plan

**Based on:** [Product-Requirements-Document.md](file:///e:/projects/WPFleet/Product-Requirements-Document.md), [manual-process-context.md](file:///e:/projects/WPFleet/manual-process-context.md), [technical_decisions.md](file:///C:/Users/amank/.gemini/antigravity/brain/998d968e-9508-4a10-926a-b4881977a4fe/technical_decisions.md)

**Stack:** Python/FastAPI · Plain HTML/JS/CSS · SQLite · SQLAlchemy/Alembic · boto3 · AWS Secrets Manager  
**Hosting:** Dedicated management EC2 · Systemd · Behind prod ALB with hostname rule  
**Deadline:** Flexible (target August 31, 2026 — superseded, see `sprint_plan.md`)

---

## Sprint mapping & amendments

> [!IMPORTANT]
> The **technical content of every phase below is unchanged and still authoritative.** What changed is when each phase runs. [sprint_plan.md](sprint_plan.md) owns the schedule; `development_plan.md` is superseded as a calendar.

| Phase | Sprint | Status |
|---|---|---|
| 0.1 Management EC2 provisioning | **9** | Moved to the end of the project |
| 0.2 Project scaffold · 1 Foundation · 2 AWS discovery · 3.1 SSM executor | 1 | ✅ Done (333 tests passing) |
| — Sprint 1 feedback remediation (`sprint1_feedback.md`) | 2 | Gates all further work |
| — UI wireframe & prototype lock (new, no phase) | 3 | |
| 3.2–3.4 WordPress discovery | 4 | |
| 4 Topology mapping & drift | 5 | |
| 5 Scanning · 6 Backup & restore | 6 | |
| 7.1–7.3 Promotion planner & Dev→Prod executor | 7 | |
| 7.4–7.6 Prod→Dev sync & promotion UI · 8.1–8.3 Testing & hardening | 8 | |
| 1.8 Deployment configuration | 9 | Needs the live host |
| 8.4 First dry run · 8.5 First live cutover | 10 | |

**Three amendments apply to the phases below:**

1. **No real AWS account contact before Sprint 9.** Phases 3–8 are built and validated against canned fixtures and a mock AWS/SSM provider (PRD §12 Phase 2). Where a phase below says "test against real AWS," read it as "test against the fixture pack; real-AWS validation happens in Sprint 9." This amends `technical_decisions.md` §8.
2. **Fixture packs are first-class deliverables.** Each AWS- or SSM-facing phase ships canned responses covering hostile and inconsistent shapes, not one happy path. Keep parsing separate from the boto3/SSM call so a reality gap in Sprint 9 is a parser fix, not a redesign.
3. **Sprint 1 code is frozen.** Modules delivered in Sprint 1 change only for a `sprint1_feedback.md` finding, a base-security defect, or unmet PRD scope.

**Two items are added that have no phase below:** the Sprint 2 remediation backlog (see `sprint1_feedback.md` §7 for the ordering) and the Sprint 3 UI wireframe prototype (`docs/wireframes/`), which locks every screen in PRD §8 and §9.11 before Sprints 4–8 implement them. UI tasks in Phases 3–7 below should be read as "implement the corresponding wireframe," not "design the screen."

---

## Phase 0 — Infrastructure & Project Scaffold

> Stand up the management EC2 and the empty project. Everything else depends on this.

### 0.1 Management EC2 Provisioning

> [!NOTE]
> **Deferred to Sprint 9.** Sprint 1 proved the app runs locally first; this section executes once the application is feature-complete and its IAM needs are known from real usage rather than guessed.

#### [NEW] `docs/ec2-setup.md`
Document and execute the manual provisioning steps:

1. **Launch EC2 instance** in the same VPC as WordPress instances
   - Ubuntu 22.04+ LTS, `t3.medium` (adjustable)
   - Private subnet with outbound internet (NAT gateway) for AWS API access
   - Security group: inbound from prod ALB only (port 8000 or 80)
2. **Create IAM instance role** `wpfleet-management-role` with policies:
   ```
   ec2:DescribeInstances, ec2:DescribeTags, ec2:DescribeVpcs, ec2:DescribeSubnets
   ssm:SendCommand, ssm:GetCommandInvocation, ssm:ListCommandInvocations,
   ssm:DescribeInstanceInformation, ssm:ListCommands
   elasticloadbalancingv2:DescribeLoadBalancers, DescribeListeners, DescribeRules,
   DescribeTargetGroups, DescribeTargetHealth, DescribeListenerCertificates
   rds:DescribeDBInstances, rds:DescribeDBClusters
   route53:ListHostedZones, route53:ListResourceRecordSets
   acm:ListCertificates, acm:DescribeCertificate
   s3:GetObject, s3:PutObject, s3:ListBucket (scoped to backup bucket)
   secretsmanager:GetSecretValue (scoped to wpfleet/* secrets)
   ```
3. **Attach role** to the management EC2 instance
4. **Install dependencies:**
   ```bash
   sudo apt update && sudo apt install -y python3.11 python3.11-venv python3-pip sqlite3 git
   ```
5. **Register as ALB target:**
   - Create target group `wpfleet-management-tg` (port 8000, health check `/api/health`)
   - Add hostname rule on prod ALB listener: `Host: wpfleet.<domain>` → `wpfleet-management-tg`
   - Ensure ACM certificate covers `wpfleet.<domain>`
6. **Security group** on prod ALB: restrict source IPs to UCSD VPN + custom IPs

### 0.2 Project Scaffold

#### [NEW] Monorepo structure
```
e:\projects\WPFleet\
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                    # FastAPI app, static file mount, startup/shutdown
│   │   ├── config.py                  # Settings via pydantic-settings (env vars)
│   │   ├── database.py                # SQLAlchemy engine, session factory, Base
│   │   ├── api/
│   │   │   ├── __init__.py
│   │   │   ├── auth.py                # Login, TOTP verification, session endpoints
│   │   │   ├── workspace.py           # Workspace config CRUD
│   │   │   ├── instances.py           # EC2/SSM instance endpoints
│   │   │   ├── sites.py               # WordPress site inventory endpoints
│   │   │   ├── discovery.py           # Trigger/status for discovery jobs
│   │   │   ├── topology.py            # Traffic path & drift endpoints
│   │   │   ├── scans.py               # Malware scan endpoints
│   │   │   ├── backups.py             # Backup/restore endpoints
│   │   │   ├── promotions.py          # Promotion plan/execute/status endpoints
│   │   │   ├── jobs.py                # Generic job status/history endpoints
│   │   │   └── audit.py               # Audit log query endpoints
│   │   ├── models/
│   │   │   ├── __init__.py
│   │   │   ├── workspace.py           # Workspace config model
│   │   │   ├── user.py                # User + TOTP model
│   │   │   ├── instance.py            # EC2Instance, SSMStatus models
│   │   │   ├── alb.py                 # ALB, Listener, Rule, TargetGroup models
│   │   │   ├── rds.py                 # RDS instance models
│   │   │   ├── site.py                # WordPressSite, Domain models
│   │   │   ├── topology.py            # TrafficPath, DriftFinding models
│   │   │   ├── scan.py                # ScanRun, ScanFinding models
│   │   │   ├── backup.py              # Backup record models
│   │   │   ├── promotion.py           # PromotionPlan, PromotionStep models
│   │   │   ├── job.py                 # Job, JobStep models
│   │   │   └── audit.py               # AuditEntry model
│   │   ├── services/
│   │   │   ├── __init__.py
│   │   │   ├── aws_client.py          # Boto3 session/client factory (uses instance role)
│   │   │   ├── ssm_executor.py        # Send SSM commands, poll results, timeout handling
│   │   │   ├── ec2_discovery.py       # EC2 + SSM instance enumeration
│   │   │   ├── alb_discovery.py       # ALB/listener/rule/target-group enumeration
│   │   │   ├── rds_discovery.py       # RDS metadata enumeration
│   │   │   ├── dns_resolver.py        # DNS resolution (dnspython)
│   │   │   ├── wp_discovery.py        # Orchestrate WordPress discovery via SSM
│   │   │   ├── topology_mapper.py     # Build end-to-end traffic paths
│   │   │   ├── drift_detector.py      # Compare intended vs observed, generate findings
│   │   │   ├── scanner.py             # Orchestrate malware/integrity scans via SSM
│   │   │   ├── backup_service.py      # Orchestrate backup/restore via SSM + S3
│   │   │   ├── promotion_planner.py   # Generate immutable promotion plans
│   │   │   ├── promotion_executor.py  # Execute promotion state machine
│   │   │   └── sync_executor.py       # Execute Prod→Dev sync
│   │   ├── jobs/
│   │   │   ├── __init__.py
│   │   │   ├── engine.py              # DB-backed job engine (create, advance, fail, cancel)
│   │   │   ├── runner.py              # Background task runner (asyncio)
│   │   │   └── state_machine.py       # State transition definitions and validation
│   │   └── core/
│   │       ├── __init__.py
│   │       ├── security.py            # Password hashing, JWT/session, TOTP
│   │       ├── audit.py               # Audit log helper (append-only writes)
│   │       └── exceptions.py          # Custom exception classes
│   ├── alembic/
│   │   ├── alembic.ini
│   │   ├── env.py
│   │   └── versions/                  # Auto-generated migration files
│   ├── tests/
│   │   ├── test_drift_detector.py
│   │   ├── test_state_machine.py
│   │   ├── test_topology_mapper.py
│   │   └── test_url_replacement.py
│   ├── requirements.txt
│   └── pyproject.toml
├── frontend/
│   ├── index.html                     # Dashboard / entry point
│   ├── css/
│   │   └── style.css                  # Global styles
│   ├── js/
│   │   ├── app.js                     # Router, polling, shared utilities
│   │   ├── api.js                     # Fetch wrapper for all API calls
│   │   ├── components.js              # Reusable UI components (tables, status badges, modals)
│   │   ├── dashboard.js               # Dashboard page logic
│   │   ├── instances.js               # EC2/SSM instance view
│   │   ├── sites.js                   # WordPress site inventory view
│   │   ├── topology.js                # Traffic path & drift view
│   │   ├── scans.js                   # Scan management view
│   │   ├── backups.js                 # Backup/restore view
│   │   ├── promotions.js              # Promotion plan/execute view
│   │   ├── jobs.js                    # Job history view
│   │   └── audit.js                   # Audit log view
│   └── pages/
│       ├── login.html
│       ├── setup.html                 # Workspace setup wizard
│       ├── instances.html
│       ├── sites.html
│       ├── site-detail.html
│       ├── topology.html
│       ├── scans.html
│       ├── backups.html
│       ├── promotions.html
│       ├── promotion-detail.html
│       ├── jobs.html
│       └── audit.html
├── scripts/                           # SSM shell scripts
│   ├── discover_wordpress.sh
│   ├── discover_runtime_model.sh      # Detect hardened vs old Apache model
│   ├── backup_files.sh
│   ├── backup_database.sh
│   ├── restore_files.sh
│   ├── restore_database.sh
│   ├── package_site.sh
│   ├── stage_site.sh
│   ├── export_database.sh
│   ├── import_database.sh
│   ├── transform_config.sh
│   ├── configure_runtime.sh           # Create user, FPM pool, Apache vhost
│   ├── validate_site.sh
│   ├── activate_site.sh
│   ├── scan_core_checksums.sh
│   ├── scan_plugin_integrity.sh
│   ├── scan_suspicious_php.sh
│   └── scan_permissions.sh
├── deploy/
│   ├── wpfleet.service                # Systemd unit file
│   └── deploy.sh                      # Pull, install deps, migrate DB, restart
├── docs/
│   ├── ec2-setup.md
│   └── iam-policy.json
├── .gitignore
├── .env.example
└── README.md
```

---

## Phase 1 — Foundation

> App skeleton, database schema, auth, job engine, audit log. No AWS calls yet.

### 1.1 Database Schema (SQLAlchemy Models + Initial Alembic Migration)

#### [NEW] `backend/app/models/workspace.py`
```python
class Workspace:
    id: int (PK)
    aws_account_id: str
    aws_region: str
    account_alias: str | None
    dev_alb_arn: str | None
    prod_alb_arn: str | None
    backup_s3_bucket: str | None
    backup_s3_prefix: str | None
    db_backup_s3_prefix: str | None    # Prefix for SQLite DB backups
    connectivity_status: str            # connected | degraded | disconnected
    last_connectivity_check: datetime | None
    created_at: datetime
    updated_at: datetime
```

#### [NEW] `backend/app/models/user.py`
```python
class User:
    id: int (PK)
    username: str (unique)
    password_hash: str
    totp_secret: str | None            # Encrypted TOTP seed
    totp_enabled: bool
    role: str                          # admin | operator (skeleton for launch)
    is_active: bool
    created_at: datetime
    last_login: datetime | None
```

#### [NEW] `backend/app/models/instance.py`
```python
class EC2Instance:
    id: int (PK)
    instance_id: str (unique)          # i-xxx
    hostname: str | None
    private_ip: str | None
    vpc_id: str | None
    subnet_id: str | None
    instance_type: str | None
    state: str                         # running | stopped | ...
    intended_role: str | None          # dev | prod | management
    placement_type: str | None         # shared | dedicated
    tags: JSON                         # Raw EC2 tags
    os_info: str | None                # From SSM
    ssm_status: str                    # online | offline | not_managed
    ssm_last_ping: datetime | None
    ssm_agent_version: str | None
    runtime_model: str | None          # hardened | legacy | unknown
    operator_confirmed: bool           # Has operator reviewed classification?
    last_discovered: datetime | None
    discovery_warnings: JSON | None
    created_at: datetime
    updated_at: datetime
```

#### [NEW] `backend/app/models/alb.py`
```python
class ALB:
    id: int (PK)
    arn: str (unique)
    name: str
    dns_name: str
    scheme: str                        # internet-facing | internal
    vpc_id: str
    intended_role: str | None          # dev | prod
    state: str
    created_at: datetime
    updated_at: datetime

class ALBListener:
    id: int (PK)
    alb_id: FK → ALB
    listener_arn: str (unique)
    port: int
    protocol: str
    certificate_arns: JSON
    created_at: datetime

class ALBRule:
    id: int (PK)
    listener_id: FK → ALBListener
    rule_arn: str (unique)
    priority: str
    conditions: JSON                   # Host headers, path patterns
    target_group_arn: str
    created_at: datetime

class TargetGroup:
    id: int (PK)
    arn: str (unique)
    name: str
    port: int
    protocol: str
    vpc_id: str
    health_check_path: str | None
    targets: JSON                      # [{instance_id, port, health, reason}]
    created_at: datetime
    updated_at: datetime
```

#### [NEW] `backend/app/models/rds.py`
```python
class RDSInstance:
    id: int (PK)
    db_instance_identifier: str (unique)
    endpoint: str
    port: int
    engine: str                        # mysql | aurora-mysql | ...
    engine_version: str
    intended_role: str | None          # dev | prod
    placement_type: str | None         # shared | dedicated
    status: str
    operator_confirmed: bool
    last_discovered: datetime | None
    created_at: datetime
    updated_at: datetime
```

#### [NEW] `backend/app/models/site.py`
```python
class WordPressSite:
    id: int (PK)
    site_id: str (unique)              # Human-readable identifier (e.g., "cfs10")
    display_name: str | None
    owner: str | None
    criticality: str | None            # low | medium | high | critical
    intended_environment: str | None   # dev | prod
    instance_id: FK → EC2Instance      # Which EC2 hosts this site
    document_root: str                 # /var/www/html/cfs10.ucsd.edu
    linux_user: str | None
    linux_group: str | None
    php_version: str | None
    php_fpm_pool: str | None
    php_fpm_socket: str | None
    apache_vhost_file: str | None
    wp_version: str | None
    active_theme: str | None
    plugins: JSON | None               # [{name, version, active}]
    uploads_path: str | None
    uploads_size_bytes: int | None
    rds_instance_id: FK → RDSInstance | None
    db_name: str | None                # WordPress database name (no credentials!)
    runtime_model: str                 # hardened | legacy
    operator_confirmed: bool
    discovery_status: str              # proposed | confirmed | stale
    last_discovered: datetime | None
    discovery_warnings: JSON | None
    created_at: datetime
    updated_at: datetime

class Domain:
    id: int (PK)
    site_id: FK → WordPressSite
    hostname: str (unique)             # cfs10.ucsd.edu
    domain_class: str                  # primary-dev | primary-prod | alternate | validation
    dns_control_mode: str              # aws-managed | external | unknown
    dns_owner: str | None              # Who to contact for external DNS
    dns_record_type: str | None        # A | CNAME | ALIAS
    dns_target: str | None             # What DNS currently resolves to
    dns_ttl: int | None
    dns_last_checked: datetime | None
    certificate_covered: bool | None
    operator_confirmed: bool
    created_at: datetime
    updated_at: datetime
```

#### [NEW] `backend/app/models/topology.py`
```python
class TrafficPath:
    id: int (PK)
    domain_id: FK → Domain
    hostname: str
    dns_target: str | None
    resolved_alb_id: FK → ALB | None
    alb_role: str | None               # dev | prod
    listener_id: FK → ALBListener | None
    rule_id: FK → ALBRule | None
    target_group_id: FK → TargetGroup | None
    target_instance_id: FK → EC2Instance | None
    target_health: str | None
    matched_vhost: str | None
    matched_document_root: str | None
    matched_site_id: FK → WordPressSite | None
    rds_instance_id: FK → RDSInstance | None
    db_name: str | None
    confidence: str                    # high | medium | low
    evidence: JSON                     # [{layer, signal, value, source}]
    last_verified: datetime
    created_at: datetime

class DriftFinding:
    id: int (PK)
    domain_id: FK → Domain | None
    site_id: FK → WordPressSite | None
    drift_type: str                    # prod_on_dev_alb | prod_on_dev_ec2 |
                                       # prod_on_dev_rds | dev_on_prod |
                                       # no_alb_rule | unhealthy_target |
                                       # cert_missing | dns_mismatch | stale_evidence
    severity: str                      # critical | warning | info
    layer: str                         # dns | alb | ec2 | rds | cert | config
    description: str
    evidence: JSON
    resolved: bool
    resolved_at: datetime | None
    resolved_by: str | None
    first_detected: datetime
    last_detected: datetime
    created_at: datetime
```

#### [NEW] `backend/app/models/scan.py`
```python
class ScanRun:
    id: int (PK)
    site_id: FK → WordPressSite
    scan_type: str                     # core_checksum | plugin_integrity |
                                       # suspicious_php | permissions | full
    status: str                        # pending | running | passed | failed | error
    started_at: datetime | None
    completed_at: datetime | None
    engine_version: str | None
    source_snapshot: str | None        # Identifier of what was scanned
    findings_count: int
    critical_count: int
    warning_count: int
    expires_at: datetime | None        # Scan result expiration
    ssm_command_id: str | None
    created_at: datetime

class ScanFinding:
    id: int (PK)
    scan_id: FK → ScanRun
    severity: str                      # critical | warning | info
    category: str                      # malware | integrity | permission | config
    file_path: str | None
    description: str
    evidence: str | None
    is_false_positive: bool
    reviewed_by: str | None
    reviewed_at: datetime | None
    exception_reason: str | None
    created_at: datetime
```

#### [NEW] `backend/app/models/backup.py`
```python
class Backup:
    id: int (PK)
    site_id: FK → WordPressSite
    environment: str                   # dev | prod
    backup_type: str                   # files | database | full
    trigger: str                       # manual | pre_promotion | scheduled
    status: str                        # pending | running | completed | failed | verified
    files_s3_key: str | None
    files_checksum: str | None
    files_size_bytes: int | None
    database_s3_key: str | None
    database_checksum: str | None
    database_size_bytes: int | None
    metadata: JSON | None              # wp_version, plugin list, etc.
    verified: bool                     # Has the backup been tested for restorability?
    job_id: FK → Job | None
    ssm_command_id: str | None
    created_at: datetime
    completed_at: datetime | None
    expires_at: datetime | None
```

#### [NEW] `backend/app/models/promotion.py`
```python
class PromotionPlan:
    id: int (PK)
    direction: str                     # dev_to_prod | prod_to_dev
    source_site_id: FK → WordPressSite
    target_site_id: FK → WordPressSite
    source_snapshot_id: str | None     # Exact release identifier
    plan_data: JSON                    # Immutable plan details (see §9.7):
    # {
    #   source: {instance_id, document_root, db_host, db_name, alb, ...}
    #   target: {instance_id, document_root, db_host, db_name, alb, ...}
    #   db_strategy: "full_replace" | "selective"
    #   tables_allow: ["wp_posts", "wp_options", ...]
    #   tables_deny: ["wp_users", "wp_comments", ...]
    #   url_replacements: [{"from": "...", "to": "..."}]
    #   file_exclusions: ["wp-content/uploads/large-file.zip"]
    #   media_strategy: "sync" | "replace" | "skip"
    #   maintenance_mode: true | false
    #   dns_control_mode: "aws-managed" | "external"
    #   dns_change_request: {...}
    #   backup_plan: {files: true, database: true, s3_prefix: "..."}
    #   rollback_plan: {files_backup_id, db_backup_id}
    #   validations: ["http_check", "wp_bootstrap", "canonical_url", ...]
    # }
    status: str                        # See state machine below
    scan_id: FK → ScanRun | None
    scan_status: str | None
    approved_by: str | None
    approved_at: datetime | None
    is_dry_run: bool
    job_id: FK → Job | None
    created_by: str
    created_at: datetime
    updated_at: datetime

    # Status values (17-state machine from PRD §9.8):
    # draft | awaiting_scan | awaiting_approval | approved | queued | running |
    # target_ready | awaiting_dns_submission | awaiting_external_dns |
    # observing_dns | post_cutover_validation | completed |
    # failed | rollback_required | rolling_back | rolled_back | cancelled
```

#### [NEW] `backend/app/models/job.py`
```python
class Job:
    id: int (PK)
    job_type: str                      # discovery | scan | backup | restore |
                                       # promotion | sync | validation
    reference_id: str | None           # Promotion plan ID, site ID, etc.
    status: str                        # pending | running | succeeded | failed |
                                       # cancelled | rolling_back | rolled_back
    started_by: str
    started_at: datetime | None
    completed_at: datetime | None
    timeout_seconds: int
    heartbeat_at: datetime | None
    retry_count: int
    max_retries: int
    error_message: str | None
    created_at: datetime

class JobStep:
    id: int (PK)
    job_id: FK → Job
    step_name: str
    step_order: int
    status: str                        # pending | running | succeeded | failed | skipped
    started_at: datetime | None
    completed_at: datetime | None
    ssm_command_id: str | None
    output_summary: str | None         # Sanitized output (no secrets)
    error_message: str | None
    created_at: datetime
```

#### [NEW] `backend/app/models/audit.py`
```python
class AuditEntry:
    id: int (PK, autoincrement)
    timestamp: datetime                # UTC
    actor: str                         # Username or "system"
    action: str                        # discovery.started | site.confirmed |
                                       # promotion.approved | backup.completed | ...
    resource_type: str                 # site | instance | promotion | backup | ...
    resource_id: str                   # The ID of the affected resource
    details: JSON                      # Action-specific metadata
    ip_address: str | None
    # NO update or delete operations on this table
```

### 1.2 FastAPI Application Core

#### [NEW] `backend/app/main.py`
- Mount `StaticFiles` for `/` pointing to `frontend/`
- Include API routers under `/api/v1/`
- Startup: initialize DB engine, run Alembic migrations on boot, start background job runner
- Shutdown: gracefully stop job runner, close DB connections
- Health endpoint: `GET /api/health` → `{status: ok, version: ...}`
- CORS middleware (same-origin, but configurable)

#### [NEW] `backend/app/config.py`
- `pydantic-settings` with `.env` file support
- Settings: `DATABASE_URL`, `SECRET_KEY`, `AWS_REGION`, `BACKUP_S3_BUCKET`, `LOG_LEVEL`, `POLLING_INTERVAL`
- No AWS credentials in config (uses instance role)

#### [NEW] `backend/app/database.py`
- SQLAlchemy async engine with `aiosqlite`
- Session factory with `async_sessionmaker`
- `Base = declarative_base()`
- WAL mode enabled for SQLite (concurrent reads during background job writes)

### 1.3 Authentication

#### [NEW] `backend/app/core/security.py`
- Password hashing with `bcrypt`
- JWT token generation and validation (access + refresh tokens)
- TOTP setup (generate secret, QR code URI) and verification via `pyotp`
- MFA requirement flag for production-mutating endpoints

#### [NEW] `backend/app/api/auth.py`
| Endpoint | Method | Description |
|---|---|---|
| `/api/v1/auth/login` | POST | Username + password → JWT (if no TOTP) or MFA challenge |
| `/api/v1/auth/mfa/verify` | POST | TOTP code → JWT |
| `/api/v1/auth/mfa/setup` | POST | Generate TOTP secret + QR URI |
| `/api/v1/auth/me` | GET | Current user info |
| `/api/v1/auth/change-password` | POST | Change password |

### 1.4 Job Engine

#### [NEW] `backend/app/jobs/engine.py`
- `create_job(type, reference_id, steps, timeout, started_by) → Job`
- `advance_step(job_id, step_name, status, output)` — advance to next step
- `fail_job(job_id, error_message)` — mark job and remaining steps as failed
- `cancel_job(job_id)` — mark as cancelled
- `get_stale_jobs(timeout_threshold)` — find jobs that missed heartbeats
- Database locking: `SELECT ... FOR UPDATE` equivalent via SQLite advisory locks to prevent concurrent operations on the same site

#### [NEW] `backend/app/jobs/runner.py`
- Background asyncio task started at app boot
- Polls for `pending` jobs every N seconds
- Dispatches to appropriate service based on `job_type`
- Updates `heartbeat_at` during execution
- Catches exceptions, marks jobs as failed, writes audit entry
- Handles app restart: resumes `running` jobs or marks them as `failed` with restart reason

#### [NEW] `backend/app/jobs/state_machine.py`
- Defines valid state transitions for each job type
- Promotion state transitions (from PRD §9.8):
  ```
  draft → awaiting_scan → awaiting_approval → approved → queued → running →
  target_ready → awaiting_dns_submission → awaiting_external_dns →
  observing_dns → post_cutover_validation → completed

  Any active state → failed → rollback_required → rolling_back → rolled_back
  Any active state → cancelled
  ```
- `validate_transition(current_state, new_state) → bool`
- `get_allowed_transitions(current_state) → list[str]`

### 1.5 Audit Log

#### [NEW] `backend/app/core/audit.py`
- `log_audit(actor, action, resource_type, resource_id, details, ip_address)`
- Writes directly to `audit_entries` table — **no ORM update/delete methods exposed**
- Timestamps are always UTC
- Utility: `export_audit(start, end, format) → JSON | CSV`

### 1.6 Workspace Configuration API

#### [NEW] `backend/app/api/workspace.py`
| Endpoint | Method | Description |
|---|---|---|
| `/api/v1/workspace` | GET | Get current workspace config |
| `/api/v1/workspace` | PUT | Update workspace (account ID, region, ALB ARNs, S3 bucket) |
| `/api/v1/workspace/connectivity` | GET | Test AWS API connectivity and report permission gaps |

### 1.7 Frontend Skeleton

#### [NEW] `frontend/index.html`
- Shell HTML with navigation sidebar
- Content area loaded dynamically via JS page router
- Navigation: Dashboard, Instances, Sites, Topology, Scans, Backups, Promotions, Jobs, Audit

#### [NEW] `frontend/js/app.js`
- Simple hash-based page router (`#/instances`, `#/sites`, etc.)
- Polling utility: `startPolling(url, interval, callback)` / `stopPolling(id)`
- Auth: store JWT in memory (not localStorage), redirect to login if 401

#### [NEW] `frontend/js/api.js`
- `api.get(path)`, `api.post(path, body)`, `api.put(path, body)`, `api.delete(path)`
- Auto-attach Authorization header
- Centralized error handling

#### [NEW] `frontend/js/components.js`
- `renderTable(columns, rows, options)` — sortable, filterable data table
- `renderStatusBadge(status)` — color-coded status indicator
- `renderModal(title, content, actions)` — confirmation dialogs
- `renderJobProgress(steps)` — step-by-step progress indicator
- `renderDriftBadge(type, severity)` — drift indicator

#### [NEW] `frontend/css/style.css`
- CSS custom properties for color palette (status colors: green/amber/red/blue/gray)
- Clean data table styles
- Status badge styles
- Form styles
- Responsive layout (sidebar + content)
- No framework dependencies

### 1.8 Deployment Configuration

#### [NEW] `deploy/wpfleet.service`
```ini
[Unit]
Description=WPFleet Management Service
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/opt/wpfleet/backend
ExecStart=/opt/wpfleet/backend/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
Restart=always
RestartSec=5
Environment=WPFLEET_ENV=production

[Install]
WantedBy=multi-user.target
```

#### [NEW] `deploy/deploy.sh`
```bash
#!/bin/bash
cd /opt/wpfleet
git pull origin main
cd backend
source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
sudo systemctl restart wpfleet
```

---

## Phase 2 — Read-Only AWS Infrastructure Discovery

> Enumerate EC2, SSM, ALB, RDS metadata. No WordPress-specific logic yet.

### 2.1 AWS Client Factory

#### [NEW] `backend/app/services/aws_client.py`
- `get_boto3_session()` — uses instance role (no explicit credentials)
- `get_client(service_name)` — returns boto3 client scoped to workspace region
- Validates workspace region matches configured region
- Wraps all calls with error handling for missing permissions — logs the gap, continues with partial results

### 2.2 EC2 + SSM Discovery

#### [NEW] `backend/app/services/ec2_discovery.py`

**EC2 enumeration:**
- `describe_instances()` with pagination
- Filters: only instances in workspace region, skip terminated
- Extracts: instance ID, private IP, VPC, subnet, type, state, tags
- Heuristic for `intended_role`: checks tags (`Environment`, `env`, `Name`) for dev/prod keywords

**SSM status:**
- `describe_instance_information()` — SSM-managed instances
- Cross-references with EC2 list to find unmanaged instances
- Extracts: SSM status (online/offline), last ping, agent version, OS info

**Proposed → Confirmed flow:**
- New instances saved with `operator_confirmed = False`
- Existing confirmed instances: update SSM status and state, preserve operator classification
- Removed instances: mark as `state = terminated`, don't delete

### 2.3 ALB Discovery

#### [NEW] `backend/app/services/alb_discovery.py`
- `describe_load_balancers()` — enumerate all ALBs in region
- `describe_listeners(alb_arn)` — listeners per ALB
- `describe_rules(listener_arn)` — host/path rules per listener
- `describe_target_groups()` — all target groups
- `describe_target_health(target_group_arn)` — per-target health
- `describe_listener_certificates(listener_arn)` — ACM cert ARNs
- Cross-reference target group instances with EC2 inventory
- Store all data in corresponding models

### 2.4 RDS Discovery

#### [NEW] `backend/app/services/rds_discovery.py`
- `describe_db_instances()` — enumerate RDS instances
- Extracts: identifier, endpoint, port, engine, version, status
- Heuristic for `intended_role`: checks tags, endpoint naming
- Does NOT attempt to connect or list databases (that requires credentials)

### 2.5 Discovery Orchestration

#### [NEW] `backend/app/api/discovery.py`
| Endpoint | Method | Description |
|---|---|---|
| `/api/v1/discovery/infrastructure` | POST | Trigger AWS infrastructure discovery job |
| `/api/v1/discovery/infrastructure/status` | GET | Get latest discovery job status |

**Job steps:** `enumerate_ec2` → `check_ssm` → `enumerate_albs` → `enumerate_rds` → `reconcile`

**Reconcile step:**
- Match ALB target groups to EC2 instances
- Match RDS endpoints to known infrastructure
- Generate a "proposed changes" diff if this isn't the first discovery
- Partial failure handling: if ALB discovery fails but EC2 succeeds, save EC2 results and report ALB failure

### 2.6 Dashboard UI (Infrastructure)

#### [NEW] `frontend/pages/instances.html` + `frontend/js/instances.js`
- Table: Instance ID, Hostname, State, SSM Status, Intended Role, Placement Type, Confirmed
- Color-coded SSM status badges (green=online, red=offline, gray=not managed)
- Button: "Run Infrastructure Discovery"
- Button per instance: "Confirm Classification" → modal to set intended_role and placement_type

#### [MODIFY] `frontend/js/dashboard.js`
- Summary cards: total instances, SSM coverage %, ALB health, RDS instances
- "Unconfirmed items" count with link to review

---

## Phase 3 — WordPress Discovery

> SSM scripts to detect WordPress installations on discovered EC2 instances.

### 3.1 SSM Executor

#### [NEW] `backend/app/services/ssm_executor.py`
- `send_command(instance_id, script_content, timeout, parameters) → command_id`
  - Uses `AWS-RunShellScript` document
  - Sets `TimeoutSeconds` and `OutputS3BucketName` for large outputs
- `poll_command(command_id, instance_id, interval, max_wait) → {status, output}`
  - Polls `get_command_invocation()` until terminal state
  - Returns sanitized output (redact patterns matching secrets/passwords)
- `cancel_command(command_id)`
- Output size limit: if stdout > 24KB, read from S3 output bucket
- Redaction patterns: DB passwords, WordPress salts, private keys, authorization headers

### 3.2 WordPress Discovery Script

#### [NEW] `scripts/discover_wordpress.sh`
Executed via SSM on each WordPress EC2 instance. Must be safe, read-only, and output structured JSON.

```bash
# Finds all WordPress installations under /var/www/html/
# For each installation, outputs:
# - document_root
# - wp_version (from wp-includes/version.php)
# - db_name, db_host (from wp-config.php, REDACTED credentials)
# - siteurl, home (via wp-cli if available)
# - active_theme
# - plugins list (name, version, active)
# - uploads_path, approximate uploads size
# - apache vhost file (matched by DocumentRoot)
# - ServerName from vhost
#
# DOES NOT output: DB passwords, salts, secret keys, wp-config.php contents
```

Key implementation details:
- Find WordPress by locating `wp-config.php` files under `/var/www/html/`
- Extract `DB_NAME` and `DB_HOST` from `wp-config.php` using grep (NOT `DB_PASSWORD` or salts)
- Use `wp-cli` if available: `sudo -u <owner> wp --path=<root> option get siteurl`
- Detect site ownership: `stat -c '%U:%G' <root>`
- Match Apache VirtualHost: grep `/etc/apache2/sites-enabled/*.conf` for matching `DocumentRoot`
- Output as JSON array, one object per site

#### [NEW] `scripts/discover_runtime_model.sh`
Detects whether an instance uses the hardened or legacy model:
- Check for per-site PHP-FPM pool files in `/etc/php/*/fpm/pool.d/`
- Check if sites are owned by site-specific users vs `www-data`
- Output: `{model: "hardened" | "legacy" | "mixed", details: [...]}`

### 3.3 WordPress Discovery Service

#### [NEW] `backend/app/services/wp_discovery.py`
- For each SSM-online EC2 instance with `intended_role` in (dev, prod):
  1. Send `discover_wordpress.sh` via SSM
  2. Send `discover_runtime_model.sh` via SSM
  3. Parse JSON output
  4. For each discovered site:
     - Match or create `WordPressSite` record
     - Match or create `Domain` records from discovered hostnames
     - Apply heuristic for `intended_environment` (domain naming + instance role)
     - Set `discovery_status = proposed` for new sites
     - Update metadata for existing confirmed sites (preserve operator overrides)
  5. Detect removed sites (present in DB but not in discovery) — mark as `stale`, don't delete

### 3.4 WordPress Discovery API & UI

#### [NEW] Endpoints added to `backend/app/api/discovery.py`
| Endpoint | Method | Description |
|---|---|---|
| `/api/v1/discovery/wordpress` | POST | Trigger WordPress discovery on all (or selected) instances |
| `/api/v1/discovery/wordpress/status` | GET | Get WordPress discovery job status |

#### [NEW] `backend/app/api/sites.py`
| Endpoint | Method | Description |
|---|---|---|
| `/api/v1/sites` | GET | List all sites (filterable by env, status, instance) |
| `/api/v1/sites/{site_id}` | GET | Site detail with all metadata |
| `/api/v1/sites/{site_id}` | PUT | Update operator-editable fields (intended_env, display_name, owner, etc.) |
| `/api/v1/sites/{site_id}/confirm` | POST | Confirm proposed discovery data |
| `/api/v1/sites/{site_id}/domains` | GET | List domains for a site |
| `/api/v1/sites/{site_id}/domains/{id}` | PUT | Update domain class, DNS control mode |

#### [NEW] `frontend/pages/sites.html` + `frontend/js/sites.js`
- Table: Site ID, Display Name, Environment, Instance, Domain(s), WP Version, Status, Confirmed
- Filters: by environment (dev/prod/all), by instance, by confirmation status
- Row click → site detail page

#### [NEW] `frontend/pages/site-detail.html`
- Full site metadata display
- Domain list with classification
- Instance info (linked)
- Database info (name, RDS endpoint — no credentials)
- Plugin/theme list
- Discovery warnings
- Edit buttons for operator-editable fields
- "Confirm" button for proposed sites

---

## Phase 4 — Traffic Path Mapping & Drift Detection

> The highest-complexity phase. Build the end-to-end path correlation engine and drift detector.

### 4.1 DNS Resolver

#### [NEW] `backend/app/services/dns_resolver.py`
- Uses `dnspython` library
- `resolve_hostname(hostname) → {record_type, target, ttl, alias_chain}`
- Resolves CNAME chains to find the terminal target
- Matches terminal target against known ALB DNS names
- `classify_dns_control(hostname, workspace)`:
  - Check Route 53 hosted zones for matching zone
  - If found → `aws-managed`
  - If not → `external` or `unknown`

### 4.2 Topology Mapper

#### [NEW] `backend/app/services/topology_mapper.py`
For each `Domain` record, build the full traffic path:

1. **DNS layer:** Resolve hostname → identify which ALB receives it (match DNS target to ALB DNS names)
2. **ALB layer:** Find matching listener rule (host header condition = hostname) → get target group
3. **EC2 layer:** Get target group's registered instances → cross-reference with `EC2Instance` records
4. **VHost layer:** Match hostname to discovered Apache VirtualHost → get document root
5. **Site layer:** Match document root to `WordPressSite` record
6. **RDS layer:** Get site's configured DB host → match to `RDSInstance` record

Store the complete path in `TrafficPath` with confidence level:
- **High:** all layers resolved and consistent
- **Medium:** some layers inferred (e.g., VHost matched by document root but hostname not in ServerName)
- **Low:** gaps or contradictions in the chain

### 4.3 Drift Detector

#### [NEW] `backend/app/services/drift_detector.py`
Compare each site's `intended_environment` against its `TrafficPath`:

| Drift Type | Detection Rule | Severity |
|---|---|---|
| `prod_on_dev_alb` | Site intended=prod, but DNS resolves to dev ALB | 🔴 critical |
| `prod_on_dev_ec2` | Site intended=prod, but traffic reaches dev EC2 | 🔴 critical |
| `prod_on_dev_rds` | Site intended=prod, but DB is on dev RDS | 🔴 critical |
| `dev_on_prod` | Site intended=dev, but traffic reaches prod infra | 🟡 warning |
| `no_alb_rule` | Domain has no matching ALB listener rule | 🟡 warning |
| `unhealthy_target` | Target group target is unhealthy | 🟡 warning |
| `cert_missing` | Domain not covered by any listener certificate | 🟡 warning |
| `dns_mismatch` | DNS target differs from expected ALB | 🟡 warning |
| `stale_evidence` | Traffic path not verified within threshold (e.g., 24h) | ℹ️ info |

**Output:** List of `DriftFinding` records — new findings created, existing findings updated (last_detected), resolved findings marked.

### 4.4 Topology API & UI

#### [NEW] `backend/app/api/topology.py`
| Endpoint | Method | Description |
|---|---|---|
| `/api/v1/topology/map` | POST | Trigger topology mapping job |
| `/api/v1/topology/paths` | GET | List all traffic paths |
| `/api/v1/topology/paths/{domain_id}` | GET | Detail for one domain's path |
| `/api/v1/topology/drift` | GET | List all active drift findings |
| `/api/v1/topology/drift/{id}/resolve` | POST | Mark drift finding as resolved |

#### [NEW] `frontend/pages/topology.html` + `frontend/js/topology.js`
- **Traffic path table:** Domain → DNS Target → ALB → Rule → Target Group → EC2 → VHost → Doc Root → RDS
- Color-coded confidence badges
- Filter: show only drifted, show all
- **Drift findings panel:**
  - Grouped by severity (critical first)
  - Each finding shows: type, affected domain/site, description, evidence, first/last detected
  - "Resolve" button with reason field

---

## Phase 5 — Malware & Integrity Scanning

> Custom scan engine: WP core checksums, plugin integrity, suspicious PHP, permission checks.

### 5.1 Scan SSM Scripts

#### [NEW] `scripts/scan_core_checksums.sh`
- Runs `sudo -u <site_user> wp --path=<root> core verify-checksums`
- Outputs JSON: `{passed: bool, mismatched_files: [...], missing_files: [...]}`

#### [NEW] `scripts/scan_plugin_integrity.sh`
- For each active plugin from `wp plugin list`:
  - Runs `wp plugin verify-checksums <plugin> --strict` (skip commercial plugins without public checksums)
- Outputs JSON: `{plugins: [{name, status, mismatched: [...]}]}`

#### [NEW] `scripts/scan_suspicious_php.sh`
- Searches `wp-content/uploads/` for `.php`, `.phtml`, `.phar` files
- Greps for common webshell signatures: `eval(base64_decode(`, `exec(`, `passthru(`, `system(`, `preg_replace` with `/e` flag, `assert(`, `create_function(`
- Checks for heavily obfuscated PHP (high entropy + short variable names)
- Outputs JSON: `{suspicious_files: [{path, reason, snippet_hash}]}`

#### [NEW] `scripts/scan_permissions.sh`
- Checks for world-writable files/directories
- Checks file ownership matches expected site user (not www-data if hardened)
- Checks `wp-config.php` permissions (should not be world-readable)
- Checks uploads `.htaccess` exists and denies PHP execution
- Outputs JSON: `{issues: [{path, type, current, expected}]}`

### 5.2 Scanner Service

#### [NEW] `backend/app/services/scanner.py`
- `run_scan(site_id, scan_type) → ScanRun`
  - Resolves site's instance and document root
  - Sends appropriate scan script via SSM
  - Parses output into `ScanFinding` records
  - Sets scan expiration (configurable, default 72 hours)
- `run_full_scan(site_id)` — runs all four scan types sequentially
- `check_scan_validity(site_id)` — returns latest valid (non-expired) scan or None
- `is_promotion_ready(site_id) → {ready: bool, blockers: [...]}`

### 5.3 Scan API & UI

#### [NEW] `backend/app/api/scans.py`
| Endpoint | Method | Description |
|---|---|---|
| `/api/v1/sites/{site_id}/scans` | GET | List scan history for a site |
| `/api/v1/sites/{site_id}/scans` | POST | Trigger a scan (body: {scan_type}) |
| `/api/v1/scans/{scan_id}` | GET | Scan detail with findings |
| `/api/v1/scans/{scan_id}/findings/{id}` | PUT | Mark finding as false positive |

#### [NEW] `frontend/pages/scans.html` + `frontend/js/scans.js`
- Per-site scan panel (linked from site detail)
- Latest scan status with severity counts
- Findings table: severity, category, file, description, evidence
- "Run Scan" button with scan type selector
- False-positive toggle per finding

---

## Phase 6 — Backup & Restore

> Standalone backup and restore, independent of promotion.

### 6.1 Backup SSM Scripts

#### [NEW] `scripts/backup_files.sh`
```
Args: SITE_PATH, S3_BUCKET, S3_KEY, SITE_USER
1. Create tar.gz of SITE_PATH (as site user for correct permissions recording)
2. Compute SHA256 checksum
3. Upload to s3://$S3_BUCKET/$S3_KEY via aws s3 cp (uses instance role)
4. Output: {s3_key, checksum, size_bytes}
```

#### [NEW] `scripts/backup_database.sh`
```
Args: DB_NAME, SECRET_ARN, S3_BUCKET, S3_KEY
1. Retrieve DB credentials from Secrets Manager
2. mysqldump with --column-statistics=0 --no-tablespaces --set-gtid-purged=OFF
3. Compress with gzip
4. Compute SHA256 checksum
5. Upload to S3
6. Output: {s3_key, checksum, size_bytes}
# Password NEVER appears in command line — use mysql_config_editor or
# read from Secrets Manager into a temp .my.cnf (mode 0600, deleted after use)
```

#### [NEW] `scripts/restore_files.sh`
```
Args: S3_KEY, S3_BUCKET, SITE_PATH, SITE_USER, SITE_GROUP, EXPECTED_CHECKSUM
1. Download archive from S3
2. Verify checksum
3. Back up current site to rollback path: /var/www/rollback/<site>/<timestamp>
4. Extract to staging path: /var/www/releases/<site>/<job_id>
5. Apply ownership: chown -R SITE_USER:SITE_GROUP
6. Apply permissions: dirs 750, files 640
7. Atomic swap: mv current → rollback, mv staged → current
8. Output: {rollback_path, staged_path, status}
```

#### [NEW] `scripts/restore_database.sh`
```
Args: S3_KEY, S3_BUCKET, DB_NAME, SECRET_ARN, EXPECTED_CHECKSUM
1. Download SQL dump from S3
2. Verify checksum
3. Export current DB as pre-restore backup (to S3)
4. Import SQL dump into target DB
5. Output: {pre_restore_backup_key, status}
```

### 6.2 Backup/Restore Service

#### [NEW] `backend/app/services/backup_service.py`
- `create_backup(site_id, environment, backup_type, trigger) → Backup`
  - Generates S3 key: `{prefix}/{env}/{site_id}/{date}/{type}.tar.gz`
  - Sends `backup_files.sh` and/or `backup_database.sh` via SSM
  - Stores `Backup` record with checksums and S3 keys
- `restore_backup(backup_id, target_site_id) → Job`
  - Validates backup exists in S3 and checksums match
  - Creates a backup of current state first (safety net)
  - Sends restore scripts via SSM
  - Runs validation after restore
- `list_backups(site_id, environment) → list[Backup]`
- `verify_backup(backup_id) → bool` — download and check checksum without restoring

### 6.3 Backup API & UI

#### [NEW] `backend/app/api/backups.py`
| Endpoint | Method | Description |
|---|---|---|
| `/api/v1/sites/{site_id}/backups` | GET | List backups for a site |
| `/api/v1/sites/{site_id}/backups` | POST | Trigger backup (body: {backup_type, environment}) |
| `/api/v1/backups/{backup_id}` | GET | Backup detail |
| `/api/v1/backups/{backup_id}/verify` | POST | Verify backup integrity |
| `/api/v1/backups/{backup_id}/restore` | POST | Restore from backup |

#### [NEW] `frontend/pages/backups.html` + `frontend/js/backups.js`
- Per-site backup list (linked from site detail)
- Backup history table: date, type, size, status, verified
- "Create Backup" button with type selector
- "Restore" button with confirmation modal (shows what will be overwritten)
- "Verify" button per backup

---

## Phase 7 — Promotion Engine

> The most complex phase. Plan builder, state machine execution, Dev→Prod, Prod→Dev, dry-run, rollback.

### 7.1 Promotion SSM Scripts

#### [NEW] `scripts/package_site.sh`
```
Args: SITE_PATH, S3_BUCKET, S3_KEY, SITE_USER, EXCLUSIONS
1. Create tar.gz of site files (excluding patterns in EXCLUSIONS)
2. Compute checksum
3. Upload to S3
4. Output: {s3_key, checksum, size_bytes, file_count}
```

#### [NEW] `scripts/stage_site.sh`
```
Args: S3_KEY, S3_BUCKET, STAGING_PATH, EXPECTED_CHECKSUM
1. Download from S3
2. Verify checksum
3. Extract to STAGING_PATH (/var/www/releases/<site>/<job_id>)
4. Output: {staging_path, file_count}
```

#### [NEW] `scripts/export_database.sh`
```
Args: DB_NAME, SECRET_ARN, S3_BUCKET, S3_KEY, TABLES (optional - for selective export)
1. Retrieve credentials from Secrets Manager
2. If TABLES specified: mysqldump only those tables
   If not: mysqldump entire database
3. Compress, checksum, upload to S3
4. Output: {s3_key, checksum, size_bytes, table_count}
```

#### [NEW] `scripts/import_database.sh`
```
Args: S3_KEY, S3_BUCKET, DB_NAME, SECRET_ARN, EXPECTED_CHECKSUM,
      TABLES_DENY (tables to preserve in target DB)
1. Download SQL dump from S3
2. Verify checksum
3. If TABLES_DENY specified:
   - Export denied tables from target DB (safety backup)
   - Import source dump (replaces allowed tables)
   - Verify denied tables are unchanged
4. If not: straight import
5. Output: {status, tables_imported, tables_preserved}
```

#### [NEW] `scripts/transform_config.sh`
```
Args: SITE_PATH, SITE_USER, URL_FROM, URL_TO, DB_NAME_TARGET, DB_HOST_TARGET,
      DB_SECRET_ARN, SKIP_COLUMNS
1. Run WP-CLI search-replace (serialized-safe):
   sudo -u SITE_USER wp --path=SITE_PATH search-replace URL_FROM URL_TO \
     --all-tables-with-prefix --skip-columns=SKIP_COLUMNS --dry-run
   (then without --dry-run if dry-run succeeds)
2. Update wp-config.php: DB_NAME, DB_HOST, DB_USER, DB_PASSWORD
   (retrieve target credentials from Secrets Manager)
3. Update siteurl and home options if needed
4. Output: {replacements_count, tables_affected, config_updated}
```

#### [NEW] `scripts/configure_runtime.sh`
```
Args: DOMAIN, SITE_USER, SITE_GROUP, SITE_PATH, PHP_VERSION
1. Create system user if not exists:
   adduser --system --group --home SITE_PATH SITE_USER
2. Apply ownership: chown -R SITE_USER:SITE_GROUP SITE_PATH
3. Apply permissions: dirs 750, files 640
4. Create PHP-FPM pool: /etc/php/PHP_VERSION/fpm/pool.d/SITE_USER.conf
5. Create Apache VirtualHost: /etc/apache2/sites-available/DOMAIN.conf
6. Enable site: a2ensite DOMAIN.conf
7. Ensure uploads .htaccess denies PHP execution
8. Validate: php-fpmPHP_VERSION -t && apache2ctl configtest
9. Reload: systemctl reload php*-fpm && systemctl reload apache2
10. Output: {user_created, fpm_pool, apache_vhost, validation_passed}
```

#### [NEW] `scripts/validate_site.sh`
```
Args: SITE_PATH, SITE_USER, EXPECTED_DOMAIN, CHECK_URL
1. Verify WordPress bootstrap: wp --path=SITE_PATH core is-installed
2. Verify siteurl matches EXPECTED_DOMAIN
3. Verify home matches EXPECTED_DOMAIN
4. Core checksum verification: wp core verify-checksums
5. Check HTTP response: curl -sI CHECK_URL (expect 200 or 301/302)
6. Check /wp-admin/ response
7. Check static asset (style.css from active theme)
8. Check PHP-FPM socket exists and is accessible
9. Check Apache error log for recent PHP fatal errors
10. Check DB connectivity: wp db check
11. Output: {checks: [{name, status, detail}], overall: pass|fail}
```

#### [NEW] `scripts/activate_site.sh`
```
Args: STAGING_PATH, SITE_PATH, ROLLBACK_PATH
1. If current site exists: mv SITE_PATH → ROLLBACK_PATH
2. mv STAGING_PATH → SITE_PATH
3. Output: {activated: true, rollback_path: ROLLBACK_PATH}
```

### 7.2 Promotion Plan Builder

#### [NEW] `backend/app/services/promotion_planner.py`

`create_promotion_plan(source_site_id, target_site_id, direction, options) → PromotionPlan`

**Steps:**
1. Load source and target site metadata
2. Validate both sites exist and are on different instances
3. Validate direction makes sense (dev→prod or prod→dev)
4. Build plan data:
   - Source/target infrastructure details
   - Database strategy (from options: full_replace or selective with allow/deny lists)
   - URL replacements (source domain → target domain for each domain pair)
   - File exclusions (user-configurable)
   - Media strategy (sync for prod→dev and dev→prod with existing prod uploads)
   - DNS control mode for target domains
   - Backup plan (always: back up target before modification)
   - Rollback plan (backup IDs, rollback paths)
   - Validation steps
5. Check preconditions:
   - Source site has a valid (non-expired) scan? → `awaiting_scan` if not
   - Target instance SSM online?
   - Target has sufficient disk space? (compare source size)
   - No other active promotion for source or target?
   - Certificate covers target domain(s)?
6. Set initial status: `draft`
7. Create audit entry
8. Return immutable plan

**Immutability:** Once `status` advances past `approved`, `plan_data` is frozen. Any material change requires a new plan.

### 7.3 Promotion Executor (Dev→Prod)

#### [NEW] `backend/app/services/promotion_executor.py`

Executes the promotion state machine. Each step is a `JobStep` with its own SSM command.

**State machine execution for `dev_to_prod`:**

| Step | SSM Script | Failure behavior |
|---|---|---|
| `lock_source` | (DB lock — no SSM) | Fail plan |
| `verify_scan` | Check scan validity | → `awaiting_scan` |
| `validate_target` | `validate_site.sh` on target | Fail plan |
| `backup_target_files` | `backup_files.sh` on target | Fail plan |
| `backup_target_db` | `backup_database.sh` on target | Fail plan |
| `package_source` | `package_site.sh` on source | Fail, cleanup |
| `export_source_db` | `export_database.sh` on source | Fail, cleanup |
| `stage_files` | `stage_site.sh` on target | Fail, cleanup staging |
| `import_database` | `import_database.sh` on target | Rollback DB |
| `transform_config` | `transform_config.sh` on target | Rollback DB |
| `configure_runtime` | `configure_runtime.sh` on target | Rollback all |
| `validate_staged` | `validate_site.sh` on target (staging path) | Rollback all |
| `activate` | `activate_site.sh` on target | Rollback all |
| `reload_services` | Reload PHP-FPM + Apache on target | Rollback all |
| `post_activation_check` | `validate_site.sh` on target (live path) | Rollback all |
| `dns_check` | DNS resolution verification (from app) | → `awaiting_dns_*` if external |
| `post_cutover_validation` | HTTP check via public URL | Complete or fail |

**Dry-run mode:** Execute all steps through `validate_staged` but skip `activate`, `reload_services`, and DNS/cutover steps. Cleans up staging directory after.

**Rollback procedure:**
1. Restore target files from backup (`restore_files.sh`)
2. Restore target database from backup (`restore_database.sh`)
3. Restore original `wp-config.php`
4. Reload services
5. Validate restored state
6. Set status → `rolled_back`
7. Audit log entry

### 7.4 Prod→Dev Sync Executor

#### [NEW] `backend/app/services/sync_executor.py`

Same infrastructure as promotion, but:
- Direction is reversed (prod → dev)
- **No scan requirement** (source is already production)
- **No approval gate** (dev is lower-risk)
- URL replacements: prod domain → dev domain
- DB credentials: replace with dev credentials
- **Safety:** prod credentials MUST NOT appear in dev wp-config.php
- After import: clear sensitive prod data from dev if configured (optional)

### 7.5 Promotion API

#### [NEW] `backend/app/api/promotions.py`
| Endpoint | Method | Description |
|---|---|---|
| `/api/v1/promotions` | GET | List all promotion plans |
| `/api/v1/promotions` | POST | Create a new promotion plan |
| `/api/v1/promotions/{id}` | GET | Plan detail with steps and status |
| `/api/v1/promotions/{id}/approve` | POST | Approve plan (requires MFA for dev→prod) |
| `/api/v1/promotions/{id}/execute` | POST | Start execution (body: {dry_run: bool}) |
| `/api/v1/promotions/{id}/cancel` | POST | Cancel plan |
| `/api/v1/promotions/{id}/rollback` | POST | Trigger rollback |
| `/api/v1/promotions/{id}/dns-submitted` | POST | Mark external DNS request as submitted |
| `/api/v1/promotions/{id}/steps` | GET | List execution steps with status |

### 7.6 Promotion UI

#### [NEW] `frontend/pages/promotions.html` + `frontend/js/promotions.js`
- **Plan list:** table of all promotions with status, source/target, direction, date
- **Create plan form:**
  - Select source site (dropdown filtered by environment)
  - Select target site (dropdown filtered by opposite environment)
  - Direction auto-detected
  - Database strategy selector: Full Replace / Selective
  - If Selective: table list with allow/deny checkboxes (pre-populated from WP table list)
  - Media strategy selector
  - File exclusion patterns (text input)
  - "Generate Plan" button
- **Plan review:** read-only display of the immutable plan data
  - Source and target details side by side
  - Checklist of preconditions (scan, disk space, SSL, etc.)
  - "Approve" button (with MFA prompt for prod actions)
  - "Execute" / "Dry Run" buttons

#### [NEW] `frontend/pages/promotion-detail.html`
- **Status header:** large status badge with state name
- **Step progress:** vertical timeline showing each step with status
  - Pending: gray circle
  - Running: blue spinning indicator
  - Succeeded: green checkmark
  - Failed: red X with error message
- **Polling:** refreshes every 3 seconds while job is active
- **Action buttons:** Cancel, Rollback (when applicable)
- **External DNS panel:** (shown when awaiting_dns)
  - Exact DNS record change to request
  - "Mark as Submitted" button
  - DNS propagation check status

---

## Phase 8 — Polish, Testing & First Cutover

> Not a new feature phase — hardening, testing, and the first real deployment.

### 8.1 Unit Tests

#### [NEW] `backend/tests/test_drift_detector.py`
- Test each drift type detection
- Test edge cases: site with no DNS, site with multiple domains, resolved drift
- Test that confirmed operator overrides aren't wiped

#### [NEW] `backend/tests/test_state_machine.py`
- Test all valid transitions
- Test that invalid transitions are rejected
- Test rollback paths
- Test dry-run flow (skips activation)
- Test resume after restart

#### [NEW] `backend/tests/test_topology_mapper.py`
- Test full path resolution with known data
- Test partial path (DNS resolves but no ALB rule match)
- Test confidence levels

#### [NEW] `backend/tests/test_url_replacement.py`
- Test serialized PHP data handling (ensure WP-CLI approach doesn't corrupt)
- Test multiple URL patterns in one replacement

### 8.2 SQLite Backup to S3

#### [MODIFY] `backend/app/services/backup_service.py`
- Add `backup_app_database()` — copies SQLite file to S3
- Configurable S3 key: `{prefix}/wpfleet-db/{date}/wpfleet.db`
- Callable from API: `POST /api/v1/admin/backup-db`
- Also callable from the job runner on a configurable interval (for future automated scheduling)

### 8.3 Security Hardening

- Review all SSM script outputs for credential leakage
- Verify TOTP enforcement on production-mutating endpoints
- Verify audit log coverage for all privileged operations
- Ensure no `DELETE` or `UPDATE` on audit table in codebase
- Review S3 key generation for path traversal
- Ensure SSM commands use `--timeout` and `--output-s3-bucket`

### 8.4 First Dry Run
1. Run infrastructure discovery
2. Run WordPress discovery
3. Run topology mapping
4. Review drift findings
5. Confirm all sites
6. Run a full scan on the pilot site
7. Create a promotion plan (dev→prod) for the pilot site
8. Execute as dry run
9. Review results

### 8.5 First Live Cutover
1. Everything from 8.4 passes
2. Create a real promotion plan for the pilot site (not dry-run)
3. Approve with MFA
4. Execute
5. Monitor step-by-step progress
6. Validate production site
7. ✅ Launch

---

## Verification Plan

### Automated Tests
```bash
cd backend
python -m pytest tests/ -v
```

### Manual Verification
1. **Phase 1:** App starts, login works, TOTP setup works, audit log records login
2. **Phase 2:** Infrastructure discovery finds EC2 instances, ALBs, RDS; dashboard shows inventory
3. **Phase 3:** WordPress discovery finds sites on each instance; site list populates; operator can confirm
4. **Phase 4:** Topology mapper builds full paths; drift detector flags known prod-on-dev domains
5. **Phase 5:** Scans execute and produce findings; expired scans block promotion
6. **Phase 6:** Backup creates S3 objects; restore recovers a dev site successfully
7. **Phase 7:** Promotion dry-run completes all steps through validation; first live cutover succeeds
8. **Phase 8:** Unit tests pass; security review clean; SQLite backup to S3 works

---

## Dependency Graph

```mermaid
graph TD
    P0["Phase 0: Infrastructure & Scaffold"] --> P1["Phase 1: Foundation"]
    P1 --> P2["Phase 2: AWS Discovery"]
    P1 --> P1F["Phase 1: Frontend Skeleton"]
    P2 --> P3["Phase 3: WordPress Discovery"]
    P2 --> P4["Phase 4: Topology & Drift"]
    P3 --> P4
    P3 --> P5["Phase 5: Scanning"]
    P3 --> P6["Phase 6: Backup & Restore"]
    P4 --> P7["Phase 7: Promotion Engine"]
    P5 --> P7
    P6 --> P7
    P7 --> P8["Phase 8: Testing & First Cutover"]
```

> [!NOTE]
> Phases 5 and 6 can be built in parallel since they're independent. Phase 4 depends on both Phase 2 (ALB/RDS data) and Phase 3 (site/domain data). Phase 7 depends on everything.
