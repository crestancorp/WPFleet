# WPFleet — Technical Decisions (Locked)

All decisions made during the design interview on August 14, 2026. This document is the foundation for the implementation plan.

---

## 1. Tech Stack

| Component | Decision | Rationale |
|---|---|---|
| **Backend** | Python + FastAPI | Async-native, excellent boto3 integration, Pydantic validation |
| **Frontend** | Plain HTML / JS / CSS served by FastAPI (`StaticFiles`) | No build step, no React/Vite, simplest for solo MVP |
| **App database** | SQLite (file on management EC2) | Zero server process, single-operator, backed up to S3 |
| **ORM** | SQLAlchemy + Alembic | Type-safe models, auto-generated migrations, SQLite-compatible |
| **Real-time updates** | Polling via `fetch()` (every few seconds) | No WebSockets complexity |
| **Job framework** | Custom SQLite-backed job queue | Job state in the same DB as audit; FastAPI background tasks + asyncio |
| **Reverse proxy** | None — FastAPI serves everything (static + API) | Nginx removed; simplest possible serving model |

---

## 2. Architecture

| Decision | Choice |
|---|---|
| **App hosting** | Dedicated management EC2 instance (not co-hosted with WordPress) |
| **SSM invocation** | Direct boto3 calls from FastAPI (no Lambda intermediary) |
| **SSM scripts** | Shell scripts in app repo, executed via `AWS-RunShellScript` SSM document |
| **Credential flow** | SSM scripts retrieve their own DB credentials from Secrets Manager at runtime using the target EC2's IAM instance role |
| **Secrets manager** | AWS Secrets Manager |
| **Deployment** | Systemd service + Python virtualenv (no Docker, no containers) |
| **Source code** | GitHub private repository (monorepo) |
| **Network access** | Behind the existing production ALB with a hostname rule (e.g., `wpfleet.ucsd.edu`), security group restricted to UCSD Health VPN + custom IPs |
| **VPC placement** | Same VPC as WordPress EC2 instances — direct network access for health checks |
| **TLS** | Terminates at ALB only; EC2 Apache listens on port 80 |

---

## 3. Monorepo Structure

```
wpfleet/
├── backend/              # FastAPI application
│   ├── app/
│   │   ├── api/          # API routes
│   │   ├── core/         # Config, security, auth
│   │   ├── models/       # SQLAlchemy models
│   │   ├── services/     # Business logic (discovery, promotion, scanning)
│   │   ├── jobs/         # Job engine (state machine, execution)
│   │   └── main.py       # FastAPI entry point
│   ├── alembic/          # Database migrations
│   ├── requirements.txt
│   └── tests/
├── frontend/             # Static HTML/JS/CSS
│   ├── index.html
│   ├── css/
│   ├── js/
│   └── pages/
├── scripts/              # SSM shell scripts (versioned)
│   ├── discover_wordpress.sh
│   ├── backup_site.sh
│   ├── restore_site.sh
│   ├── export_database.sh
│   ├── import_database.sh
│   ├── promote_files.sh
│   ├── configure_runtime.sh
│   ├── validate_site.sh
│   └── scan_malware.sh
├── docs/
│   ├── PRD.md
│   └── manual-process-context.md
├── .github/
└── README.md
```

---

## 4. Authentication & Authorization

| Decision | Choice |
|---|---|
| **Auth model** | Local username/password + TOTP MFA for production actions |
| **Approval model** | Solo operator with self-approval checkpoint (plan shown, explicit confirm) |
| **RBAC** | Skeleton for launch (admin role only); mature RBAC is post-launch |
| **Session management** | JWT or session cookie (implementation detail) |

---

## 5. Data Model

| Decision | Choice |
|---|---|
| **Source of truth** | Hybrid: discovery proposes → operator confirms → DB stores confirmed state. Manual overrides are first-class and never silently wiped. |
| **Site ↔ Domain relationship** | One-to-many: a site has multiple domains, each with a class (`primary-dev`, `primary-prod`, `alternate`, `validation`) |
| **Initial classification** | Heuristic proposal (domain naming, ALB routing, tags) with mandatory operator confirmation during setup wizard |
| **Audit log** | Append-only SQLite table (no UPDATE/DELETE), exportable as JSON/CSV, backed up to S3 |
| **Inventory backup** | SQLite DB file backed up to configurable S3 bucket |

---

## 6. Environment & Infrastructure Facts

| Fact | Value |
|---|---|
| **Region** | `us-west-2` |
| **WordPress sites** | ~65 total across ~5 EC2 instances |
| **Instance distribution** | 1 shared instance (~50 sites), 1 shared (~6 sites), 1 shared (~7 sites), 3 dedicated (1 site each) |
| **Multisite** | No multisite installations |
| **Dev/Prod co-location** | Never — dev and prod always on separate EC2 instances |
| **Per-site isolation status** | Mixed: some instances hardened (per-site user/FPM/socket), some still on old Apache/www-data model |
| **Isolation enforcement** | Promotion always enforces hardened model on target (progressive hardening) |
| **SSM Agent status** | Unknown — first thing to verify during setup |
| **TLS termination** | ALB only (ACM certificates); Apache on port 80 |
| **S3 backup bucket** | Existing bucket available; bucket name to be provided |
| **Dev RDS endpoint** | Unknown — to be discovered |
| **Prod RDS endpoint** | `proddb.qiaws.edu` (to be verified) |
| **Management EC2** | Needs to be provisioned (IAM role, VPC placement, security group) |

---

## 7. Launch Scope

### In scope for launch:
1. Workspace configuration (account, region, ALB identification)
2. EC2 + SSM discovery and connectivity inventory
3. ALB, listener, rule, target group, target health discovery
4. RDS metadata discovery
5. WordPress site discovery via SSM scripts
6. End-to-end traffic path mapping (DNS → ALB → EC2 → doc root → RDS)
7. Environment drift detection (prod domains on dev infrastructure)
8. DNS ownership classification (AWS-managed vs external)
9. Malware and integrity scanning
10. Dev → Prod promotion (plan, dry-run, execute)
11. Prod → Dev sync
12. Standalone backup and restore
13. Audit log
14. Dashboard / inventory UI

### Out of scope for launch:
- New-site provisioning (fast-follow)
- Automated discovery scheduling (manual trigger only for MVP)
- Mature RBAC/MFA (skeleton only)
- External DNS mutation
- Two-person approval
- ClamAV / external malware engine integration

### Deadline
August 31 target is **not hard** — can stretch. Build it right rather than cut corners.

---

## 8. Testing Strategy

| Approach | Scope |
|---|---|
| **Unit tests** | Core logic: drift detection, promotion state machine, URL replacement |
| **Integration tests** | Dry-run against real AWS (the real infrastructure IS the integration test) |
| **Mocked AWS** | Not for launch — skip moto/localstack |
| **Non-negotiable gate** | Dry-run before first live cutover (cannot be skipped under any circumstances) |

---

## 9. Development Workflow

| Step | How |
|---|---|
| **Develop** | Locally on Windows, using AWS CLI credentials for boto3 |
| **Push** | To GitHub private repo |
| **Deploy** | Pull on management EC2, restart systemd service |
| **Test** | Against real AWS from the management EC2 |
| **AI agent split** | Antigravity for parallel isolated workstreams (SSM scripts, backup automation); primary codebase in one agent |
