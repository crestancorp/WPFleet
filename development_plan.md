# WPFleet — Development Plan

**Based on:** [implementation_plan.md](file:///C:/Users/amank/.gemini/antigravity/brain/998d968e-9508-4a10-926a-b4881977a4fe/implementation_plan.md), [technical_decisions.md](file:///C:/Users/amank/.gemini/antigravity/brain/998d968e-9508-4a10-926a-b4881977a4fe/technical_decisions.md), and the PRD.
**Timeline:** 3 Weeks (Target Launch: August 31, 2026)
**Resource:** 1 Solo Developer / AI-assisted

This development plan maps the implementation phases into a chronological, week-by-week execution schedule.

---

## Week 1: Foundation & Discovery (August 10 - August 16)
**Goal:** Stand up the management environment, build the core application skeleton, and achieve full read-only visibility into the AWS and WordPress infrastructure.

### Milestone 1.1: Project Scaffold (Phase 0 & 1)
- Provision the management EC2 instance with the required IAM role and network access (as validated by the VPN architecture requirements).
- Initialize the monorepo structure (FastAPI, SQLite, basic HTML/JS/CSS frontend).
- Implement the core database schema (SQLAlchemy models) for all domains (workspace, instances, sites, topology, jobs).
- Set up the local authentication flow (username/password + TOTP).
- Build the DB-backed async job engine capable of running background tasks.

### Milestone 1.2: AWS Infrastructure Discovery (Phase 2)
- Implement `aws_client.py` using the EC2 instance role.
- Build EC2 and SSM enumeration to identify all target instances and their management status.
- Build ALB, listener, rule, and target group discovery.
- Build RDS metadata discovery.
- Implement the UI dashboard to display infrastructure inventory.

### Milestone 1.3: WordPress Discovery (Phase 3)
- Write the read-only `discover_wordpress.sh` and `discover_runtime_model.sh` SSM scripts.
- Implement the `wp_discovery.py` service to execute scripts across instances and parse the JSON results.
- Create the "Proposed vs Confirmed" workflow in the UI, allowing the operator to review and confirm discovered sites and their intended environments.

**End of Week 1 Deliverable:** A working dashboard that automatically maps all AWS infrastructure and WordPress sites, showing which EC2 instances they reside on, without any manual data entry.

---

## Week 2: Mapping, Scanning, & Backups (August 17 - August 23)
**Goal:** Correlate the discovered infrastructure into end-to-end traffic paths, identify drift, and implement standalone operational safety tools (scans and backups).

### Milestone 2.1: Traffic Path Mapping & Drift (Phase 4)
- Implement DNS resolution to trace domain names to their AWS targets.
- Build the `topology_mapper.py` to correlate DNS → ALB → Target Group → EC2 → VHost → Document Root → RDS.
- Implement the `drift_detector.py` to identify violations (e.g., prod domain on dev infrastructure, missing certificates, broken ALB rules).
- Build the UI to display the end-to-end topology and highlight drift findings.

### Milestone 2.2: Malware & Integrity Scanning (Phase 5)
- Write the SSM scanning scripts (`scan_core_checksums.sh`, `scan_plugin_integrity.sh`, `scan_suspicious_php.sh`, `scan_permissions.sh`).
- Implement the scanning service in FastAPI to orchestrate these checks.
- Build the UI for operators to run scans, view findings, and mark false positives.

### Milestone 2.3: Standalone Backup & Restore (Phase 6)
- Write the SSM backup/restore scripts (`backup_files.sh`, `backup_database.sh`, `restore_files.sh`, `restore_database.sh`) leveraging the existing S3 bucket.
- Implement the API and background jobs for triggering backups and restores.
- Build the UI for managing backups and verifying their integrity.

**End of Week 2 Deliverable:** The application now provides deep visibility into traffic flow and misconfigurations, and operators can manually scan or backup any site securely.

---

## Week 3: The Promotion Engine & Launch (August 24 - August 31)
**Goal:** Build the complex Dev-to-Prod promotion state machine, thoroughly test it, and perform the first live cutover.

### Milestone 3.1: Promotion State Machine & Scripts (Phase 7)
- Write the mutating SSM scripts for packaging, staging, exporting/importing databases, transforming configurations (serialized-safe URL replacement), and configuring the runtime (per-site isolation).
- Build the `promotion_planner.py` to generate immutable, auditable promotion plans (including selective database table allow/deny lists).
- Implement the `promotion_executor.py` 17-state machine to orchestrate the steps safely, including the dry-run path and rollback mechanisms.
- Implement the UI to build plans, approve them (MFA gated), and monitor live execution progress.

### Milestone 3.2: Prod-to-Dev Sync (Phase 7)
- Adapt the promotion engine to support the lower-risk Prod-to-Dev synchronization workflow.

### Milestone 3.3: Testing, Hardening & Cutover (Phase 8)
- Write unit tests for critical paths: URL replacement logic, drift detection, and state machine transitions.
- Perform end-to-end dry-runs against the real AWS infrastructure using the pilot site (low criticality, AWS-managed DNS).
- Validate rollback procedures by intentionally failing a dry-run step.
- Verify security group rules, IAM policies, and audit log append-only constraints.

**Launch Day (August 31):**
- Execute the first *live* promotion for the pilot site through the UI.
- Verify post-cutover validation checks pass.

---

## Risk Management & Flexibility
- The August 31 deadline is explicitly **not a hard deadline**.
- If timeline pressure occurs, UI polish will be sacrificed first.
- The **dry-run** before the first live cutover is a non-negotiable gate. It cannot be skipped under any circumstances to save time.
- If complexities arise with the promotion state machine in Week 3, development will extend into September to ensure database and content safety.
