# Product Requirements Document

**Working title:** WordPress Fleet Manager  
**Status:** Locked for launch build — solo, AI-assisted.
**Original draft:** July 27, 2026  
**Revised:** August 10, 2026

## 1. Product summary

Build a secure, centralized application for discovering and managing WordPress sites hosted on EC2 in a single AWS account and a single AWS region per application workspace.

The application will use AWS Systems Manager (SSM), rather than direct SSH access, to:

- Identify eligible EC2 instances.
- Verify that the SSM Agent is installed, running, and connected.
- Discover WordPress installations on shared and dedicated instances.
- Map each site's domains to its actual serving path: DNS, Application Load Balancer (ALB), listener rule, target group, EC2 instance, document root, and RDS database.
- Distinguish a site's intended environment from the infrastructure currently serving it.
- Identify production domains that are still routed through development infrastructure.
- Provision newly requested WordPress sites on approved development or production infrastructure after validating the domain's actual routing.
- Run automated malware, integrity, and promotion-readiness checks.
- Prepare and, in a later phase, execute controlled dev-to-prod promotions.
- Track DNS changes that may be automated in AWS or require an external domain owner's action.

The intended experience is that an authorized operator can inspect the WordPress estate, understand the real traffic and database topology, and move a site toward a compliant production state without manually connecting to servers.

## 2. Confirmed scope and hosting topology

The following facts are requirements, not open assumptions.

### 2.1 Workspace boundary

- A workspace represents exactly one AWS account and one AWS region.
- All sites in a workspace are assumed to be in that account and region.
- Sites may exist in other regions, but they must not be discovered or operated on from that workspace.
- Supporting multiple accounts or multiple regions in one workspace is outside the initial scope.
- The workspace's account and region are selected during setup and treated as a security boundary for discovery and operations.

### 2.2 Load balancers and network placement

- There are two public Application Load Balancers in scope: one designated for development and one designated for production.
- The load balancers route traffic to EC2 instances hosted in private subnets.
- A typical development domain, such as `sonicarts-dev.ucsd.edu`, points to the development ALB and reaches a shared development EC2 instance.
- A typical production domain, such as `sonicarts.ucsd.edu`, should point to the production ALB and reach an approved production EC2 instance.
- This convention is not consistently enforced. Some production domains currently point to the development ALB and development EC2 instance.
- A production-looking domain must therefore not be treated as proof that the site is on production infrastructure.

### 2.3 EC2 placement

- Development sites are currently concentrated on shared development EC2 infrastructure.
- Production sites are distributed across multiple production EC2 instances.
- Some production EC2 instances host groups of sites.
- Some high-importance sites have dedicated production EC2 instances.
- Shared and dedicated placement must both be first-class, supported topologies.

### 2.4 Database placement

- Development and production use separate RDS servers.
- Multiple production sites may share the production RDS server while using distinct databases or schemas.
- At least one production site uses a dedicated RDS server.
- The system must discover or explicitly record database placement per site. It must not infer database environment or ownership from the domain, ALB, or EC2 instance alone.

### 2.5 DNS ownership

- Some DNS zones or records are controlled directly in AWS and are operationally easier to change.
- Other domains are controlled by external domain owners. A routing change normally requires a request and may take approximately one business day after submission.
- Promotion may therefore include an `awaiting external DNS` stage and must not be reported as complete until the observed DNS and ALB path match the approved target.

## 3. Core concepts

The product must model these concepts independently.

| Concept | Meaning |
| --- | --- |
| Intended environment | Whether the site is meant to be development or production. |
| Domain class | Whether a hostname is a development-specific, production, alternate, or temporary validation domain. |
| Actual serving environment | The ALB, target group, EC2 instance, and document root currently receiving traffic for a hostname. |
| Database environment | The RDS server and database used by the site. |
| DNS control mode | AWS-managed, externally managed, or unknown. |
| Placement compliance | Whether domain, ALB, EC2, and RDS placement match the approved environment mapping. |
| Promotion state | The state of the content/configuration release and any infrastructure or DNS cutover. |

Environment classification must be evidence-based and explainable. Tags, domain naming, ALB identity, EC2 placement, and RDS placement are signals; none is independently authoritative unless an administrator has configured it as such.

The interface should clearly show both **intended** and **observed** placement. A production domain on the development ALB is a drift condition, not a reason to silently reclassify the development stack as production.

## 4. Problem statement

WordPress sites are spread across shared and dedicated EC2 instances with separate development and production infrastructure. Historical exceptions have mixed environment boundaries. Operators may not have a reliable view of:

- Which EC2 instances host WordPress.
- How many sites exist on each shared or dedicated instance.
- Which domains are intended for development or production.
- Which ALB, listener rule, target group, EC2 instance, document root, and RDS server actually serve each domain.
- Which production domains are still routed to development infrastructure.
- Whether a domain change can be made in AWS or requires an external request.
- Whether an instance is reachable through SSM.
- Whether a site contains malware or suspicious modifications.
- Whether development content is safe and ready for production.
- Whether production data can be replaced or must be preserved.
- What changed during a promotion and how to recover if it fails.

Manual discovery and promotion are slow, inconsistent, difficult to audit, and vulnerable to human error. DNS lead time encourages operators to keep production domains on development infrastructure, which weakens environment separation and makes the word "production" ambiguous. A failed migration can also cause downtime, data loss, broken URLs, leaked credentials, or accidental promotion of malicious files.

## 5. Product goals

The product should:

- Provide a complete inventory of in-scope WordPress sites in one account and region.
- Use SSM for remote discovery and operations, avoiding inbound SSH access.
- Reconstruct and display each domain's end-to-end serving path.
- Show intended environment and actual placement without conflating them.
- Detect environment drift, especially production domains on development ALB, EC2, or RDS resources.
- Provide a repeatable workflow for creating new WordPress sites on either the development or production stack.
- Support shared and dedicated EC2 and RDS topologies.
- Provide repeatable malware, integrity, and readiness checks.
- Produce a controlled promotion plan that includes content, database, ALB, certificate, and DNS dependencies.
- Protect databases, uploaded content, configuration, and secrets during migration.
- Validate the production target before requesting or making a traffic change.
- Account for externally managed DNS and its lead time.
- Maintain a detailed audit trail for discovery, mapping, scanning, approval, migration, activation, DNS waiting, and rollback.
- Preserve the last valid inventory if a discovery run is incomplete.

## 6. Non-goals for the initial release

The first release will not:

- Aggregate multiple AWS accounts or regions into one workspace.
- Provide a general-purpose EC2 terminal or shell.
- Replace WordPress administration.
- Allow arbitrary commands through the web interface.
- Automatically remediate malware without explicit approval.
- Discover sites outside the configured account and region.
- Manage non-WordPress applications.
- Perform an unreviewed production promotion.
- Assume that changing site files alone completes a promotion.
- Automatically mutate DNS, ALB listeners, target groups, certificates, or production infrastructure until the read-only topology model and promotion workflow have been validated.
- Guarantee detection of every possible form of malware.
- Replace backups, disaster recovery, or AWS account security controls.
- Automatically make changes in externally owned DNS systems.

## 7. Target users

### Platform administrator

Configures the workspace account and region, IAM roles, resource mappings, environment rules, ALB roles, DNS ownership, discovery schedules, policies, and user access.

### WordPress operator

Reviews discovered sites, resolves ambiguous mappings, runs scans, prepares promotions, submits DNS requests, and monitors execution.

### Security reviewer

Reviews malware findings, suspicious changes, scan results, topology drift, and security exceptions.

### Approver

Authorizes production promotions and infrastructure or traffic changes when approval is required.

### Auditor

Reviews immutable records of discovery, mapping changes, scans, approvals, executions, DNS waits, failures, and rollbacks.

## 8. Core user journeys

### 8.1 Configure a workspace

1. An administrator selects one AWS account and one region.
2. The system verifies its configured IAM role and required read-only permissions.
3. The administrator identifies the development and production ALBs.
4. The administrator configures known development and production EC2 and RDS resources, or approves their discovered classification.
5. The administrator marks DNS zones or records as AWS-managed, externally managed, or unknown.
6. The system records permission gaps without accepting resources from another account or region.
7. No long-lived AWS access keys are stored.

### 8.2 Provision a new WordPress site

1. A requester supplies the new site's domain, owner, intended environment, and any placement or criticality requirements.
2. The domain will commonly have already been pointed to either the development ALB or the production ALB before the site request is submitted.
3. The system resolves the domain and identifies which ALB currently receives it; it does not infer the requested environment from that routing alone.
4. The operator confirms whether the new site should be created on shared development infrastructure, shared production infrastructure, or an approved dedicated production resource.
5. The system checks for domain, listener-rule, virtual-host, document-root, and database-name collisions; verifies certificate coverage; and validates target capacity and health.
6. If the observed ALB conflicts with the intended environment, the workflow blocks or records an approved exception instead of silently provisioning to the wrong stack.
7. After approval, the system creates the site using a versioned, idempotent workflow: database and least-privilege credentials, WordPress files and configuration, web-server virtual host, required ALB routing association, and inventory record.
8. Secrets are stored through the approved secrets mechanism and are never returned in job output.
9. The system validates HTTPS, WordPress bootstrap, database connectivity, canonical URL, and actual routing.
10. The site is marked ready only when the observed domain path and provisioned resources match the approved plan, or when an explicit temporary routing exception has been recorded.

New sites may be created directly in development or production. Creating a new site directly in production is a production action and requires the stronger authorization, backups, and audit controls applicable to that environment.

### 8.3 Discover infrastructure and WordPress sites

1. The application enumerates EC2, SSM managed-node status, the two ALBs, listeners, rules, target groups, registered targets, and relevant RDS metadata in the workspace region.
2. It runs a predefined, versioned discovery document through SSM on approved EC2 instances.
3. The script detects WordPress installations, document roots, virtual hosts, and safe database identifiers.
4. Sensitive values are excluded or redacted before results are returned.
5. Validated results are promoted into the active inventory.
6. Partial failures do not erase the last known valid topology.

### 8.4 Reconcile a site's actual serving path

1. The system resolves each known hostname and records its DNS target or alias chain.
2. It correlates the hostname with the development or production ALB.
3. It evaluates listener host rules, target groups, target health, EC2 instances, web-server virtual hosts, document roots, and RDS placement.
4. It compares the observed path with the site's intended environment.
5. Ambiguous or conflicting evidence is shown for operator review rather than silently guessed.
6. Drift is categorized by layer: DNS, certificate, ALB, EC2, web root, or database.

### 8.5 Scan a site

1. An operator selects a specific site and source release.
2. Malware, integrity, configuration, and readiness checks run against an isolated copy or snapshot where practical.
3. Findings are categorized by severity.
4. The report records the scan engine, signature version, evidence summary, and source identity.
5. A failed or expired scan blocks production promotion unless an authorized exception is recorded.

### 8.6 Plan and promote development to production

1. The operator selects a development site and an approved production target.
2. The application generates an immutable promotion plan.
3. The plan identifies whether the target uses shared or dedicated EC2 and RDS resources.
4. Preconditions, scan status, mappings, backups, database policy, ALB rule, certificate coverage, capacity, and DNS ownership are checked.
5. An approver authorizes the plan if required.
6. The system creates recoverable backups or snapshots appropriate to the site's topology.
7. Files, database content, configuration transformations, and serialized-safe URL replacements are staged and validated.
8. The production target is tested before public traffic changes, using a safe validation hostname, direct target validation, or controlled `Host` header checks.
9. For AWS-managed DNS, an approved future phase may automate cutover. For external DNS, the system generates the exact requested record change and enters `awaiting external DNS`.
10. The system observes DNS propagation and the actual ALB target; it does not rely only on an operator marking the request complete.
11. Post-promotion checks run after real traffic reaches the intended production path.
12. The operation completes or enters a defined rollback or recovery state.

## 9. Functional requirements

### 9.1 Workspace and AWS inventory

The application must:

- Require exactly one AWS account ID and one AWS region per workspace.
- Reject or ignore resources outside that boundary.
- Use IAM roles and temporary credentials.
- Record account ID, alias or display name, region, and connectivity status.
- Discover EC2 instances, VPC/subnet placement, relevant tags, SSM status, ALBs, listeners, rules, target groups, registered targets, target health, and safe RDS metadata.
- Allow explicit environment and resource-role mappings where tags are absent or inconsistent.
- Treat configured development/production roles as metadata distinct from observed routing.
- Report missing permissions without discarding successful discovery results.

### 9.2 SSM management

The application must:

- Detect whether SSM Agent is installed, connected, and usable.
- Display last known SSM ping and operating-system information.
- Use predefined SSM documents or tightly controlled command templates.
- Reject arbitrary shell input from users.
- Apply timeouts and output-size limits.
- Record command status and sanitized output.
- Support cancellation where SSM permits it.
- Avoid displaying environment variables or files that may contain secrets.

Bootstrapping an instance that is not managed by SSM is a separate administrative workflow. The application cannot remotely start an absent or disconnected agent without another established management mechanism.

### 9.3 WordPress site inventory

Where available and permitted, collect:

- AWS account and region.
- EC2 instance ID, hostname, subnet, and intended resource role.
- Shared or dedicated instance classification.
- Operating system and web server.
- Site identifier, display name, owner, and criticality.
- Intended environment.
- Primary, alternate, development, production, and validation domains.
- WordPress document root and virtual-host association.
- WordPress core, PHP, active theme, and plugin versions.
- Multisite status.
- Upload directory location and approximate size.
- RDS identifier or endpoint alias, database name, and shared/dedicated classification, without credentials.
- TLS and endpoint status.
- Last successful discovery time and discovery warnings.

The inventory must never store database passwords, WordPress salts, private keys, access tokens, or complete configuration files.

### 9.4 New-site provisioning

The application should support an approved, auditable provisioning plan for each new site. The plan must record:

- Requested primary domain, site owner, intended environment, criticality, and request reference.
- Observed DNS record, current ALB destination, DNS control mode, and certificate status.
- Selected shared or dedicated EC2 target, document root, virtual-host configuration, RDS server, and database name.
- Whether the selected infrastructure agrees with the intended environment.
- Required approvals, preflight results, execution steps, validation steps, and cleanup or rollback actions.

The provisioning workflow must:

- Accept domains that already point to either the development or production ALB.
- Treat the current DNS target as observed input, not as authorization to choose an environment.
- Detect reuse or collision of a hostname, ALB rule, document root, database, or site identifier.
- Use versioned, allow-listed SSM automation rather than arbitrary commands.
- Generate unique database credentials and store them in the approved secrets manager without exposing them in logs or inventory.
- Be idempotent so retrying a failed step does not create duplicate databases, configurations, or routing rules.
- Preserve unrelated sites on shared EC2 and RDS resources.
- Require production authorization when any production EC2, RDS, ALB, or domain path is affected.
- Record an explicit, time-bounded exception if a production domain is intentionally launched on development infrastructure.
- Discover the completed installation back into inventory and compare observed state with the approved provisioning plan.
- Fail safely and provide cleanup or manual-recovery instructions for partially created sites.

Suggested provisioning states are `Requested`, `Preflight`, `Awaiting approval`, `Provisioning`, `Validating`, `Routing mismatch`, `Ready`, `Failed`, `Cleanup required`, and `Cancelled`.

### 9.5 Traffic and topology mapping

For every hostname, the application should record:

- Expected domain class and intended environment.
- DNS control mode and responsible owner or team, if known.
- Current DNS record type, target, TTL, and last observation.
- Resolved ALB identity and its configured role.
- Matching listener, certificate coverage, listener rule, priority, and target group.
- Registered and healthy EC2 targets.
- Matched virtual host and WordPress document root.
- Site database and RDS placement.
- Confidence, evidence, and last verified time for every inferred mapping.

The system must flag at least these conditions:

- Production domain on the development ALB.
- Production domain reaching a development EC2 instance.
- Production site using the development RDS server.
- Development domain reaching production infrastructure unexpectedly.
- Hostname with no matching ALB rule.
- ALB rule with an unhealthy or missing target.
- Domain not covered by the expected certificate.
- DNS target that differs from the approved mapping.
- Site with contradictory, incomplete, or stale evidence.

Topology drift findings are advisory in the first release unless a promotion policy explicitly makes them blocking.

### 9.6 Malware and integrity scanning

The initial policy should support:

- WordPress core checksum validation.
- Plugin and theme integrity checks where trusted checksums exist.
- Detection of unexpected executable files in writable directories.
- Identification of suspicious PHP patterns and obfuscated payloads.
- Scanning of newly introduced or modified files.
- Detection of dangerous configuration or file permissions.
- Optional integration with one or more dedicated malware engines.
- Scan-engine and signature version tracking.
- Severity classification, evidence summaries, false-positive review, and documented exceptions.
- Scan expiration so old results cannot authorize a new release.

Scans should run against a snapshot, staging copy, or otherwise isolated source whenever practical. Production availability must not depend on a resource-intensive scan running on the live server.

### 9.7 Promotion planning

Before execution, a promotion plan must identify:

- Source and target sites and intended environments.
- Exact source snapshot or release identifier.
- Source and target ALB, target group, EC2 instance, document root, RDS server, and database.
- Shared-resource blast radius and any dedicated-resource exceptions.
- Files to include or exclude.
- Database migration strategy.
- Domain and URL replacements.
- Environment-specific configuration and secrets references.
- Upload/media synchronization strategy.
- Maintenance-mode requirements and expected downtime.
- Backup and rollback points.
- Infrastructure capacity constraints.
- Required approvals.
- Current scan and readiness results.
- Certificate and ALB rule readiness.
- DNS control mode, requested record change, TTL, owner, and expected waiting period.
- Pre-cutover, post-cutover, and post-DNS validation steps.

Plans must be immutable after approval. Any material change creates a new plan and requires revalidation.

### 9.8 Promotion execution and state model

The workflow must use discrete, resumable, and auditable steps rather than one large remote script. A typical execution is:

1. Lock the approved source release.
2. Run or verify a current malware scan.
3. Validate target health, storage, capacity, and topology.
4. Back up the production database and files with awareness of shared resources.
5. Package and checksum source artifacts.
6. Transfer or stage artifacts securely.
7. Apply environment-specific configuration.
8. Migrate the database according to the approved policy.
9. Perform serialized-safe WordPress URL replacement.
10. Validate files, database connectivity, and WordPress bootstrap.
11. Validate the production target before public cutover.
12. Prepare the production ALB rule and certificate, when authorized.
13. Change AWS-managed DNS or generate and track an external DNS request, according to policy.
14. Observe DNS and routing convergence.
15. Run post-deployment checks on the public production URL.
16. Complete, roll back, or enter manual recovery.

The interface must distinguish at least:

- Draft
- Awaiting scan
- Awaiting approval
- Approved
- Queued
- Running
- Target ready
- Awaiting DNS request submission
- Awaiting external DNS
- Observing DNS propagation
- Post-cutover validation
- Failed
- Rollback required
- Rolling back
- Rolled back
- Completed
- Cancelled

A job must not enter `Completed` merely because files and a database were copied. The observed production hostname must reach the approved production path and pass validation, unless the approved plan explicitly ends before cutover.

### 9.9 Database and content safety

The product must not assume that every dev-to-prod migration can overwrite the entire production database.

Supported strategies should eventually include:

- Full replacement for a new site with no production user activity.
- Selected configuration or content migration.
- Code-only promotion.
- Media synchronization.
- A custom reviewed migration plan.

Production users, comments, form submissions, analytics, and other live data must be protected from accidental replacement. The initial release should support only a clearly defined low-risk migration model.

**Launch scoping decision:** "Selected configuration or content migration" is implemented for launch as an explicit, per-plan table/collection allow-list and deny-list — the operator marks which database tables are promoted from source and which production tables (users, comments, orders, analytics, etc.) are always preserved untouched. This is not a generic content-merge engine; it is a reviewed, per-site list that the operator sets when building the promotion plan. Serialized-safe URL replacement runs only against promoted tables. A freeform "custom reviewed migration plan" beyond this allow/deny model is out of scope for launch.

For shared RDS servers:

- Operations must be scoped to the selected site's database or schema.
- A site-level rollback must not overwrite unrelated sites.
- A whole-instance RDS snapshot may be an additional recovery point, but it is not by itself a safe site-level restore procedure.
- Database concurrency and storage impact must be considered before snapshots, exports, imports, or restores.

For a dedicated RDS server, broader snapshot and restore options may be available, but must still be explicit in the plan.

### 9.10 Validation and rollback

Before activation, validate:

- HTTP and HTTPS response.
- WordPress bootstrap and database connectivity.
- Expected canonical domain and URL.
- Key page rendering.
- Admin endpoint behavior without logging credentials.
- Static assets and media.
- PHP errors and relevant application logs.
- Checksums of transferred artifacts.
- ALB target health and host-based routing.
- Certificate coverage.

Rollback must have:

- A defined rollback point.
- A retained and verified production backup.
- Separate file, database, ALB, and DNS recovery actions where relevant.
- Clear eligibility and point-of-no-return rules.
- A safe response for external DNS that cannot be reversed immediately.
- Operator-visible progress and post-rollback validation.
- Audit records of the reason and outcome.

### 9.11 Dashboard

The interface should provide:

- Workspace account and region summary.
- EC2 and SSM coverage.
- Development and production ALB health.
- WordPress site inventory grouped by intended environment and actual placement.
- Shared and dedicated EC2/RDS views.
- End-to-end domain routing views.
- Environment drift and unresolved mappings.
- Sites with outdated or failed discovery.
- Malware findings and scan status.
- Promotion readiness and approval queue.
- Jobs awaiting an external DNS change.
- New-site requests, provisioning progress, routing mismatches, and partial installations requiring cleanup.
- Current and historical jobs, failures requiring attention, and audit history.

## 10. Security requirements

- Do not request or store static AWS access keys.
- Use IAM roles, STS temporary credentials, and the standard AWS credential provider chain.
- Scope credentials and every AWS request to the workspace account and region.
- Separate read-only discovery permissions from promotion and traffic-change permissions.
- Apply least privilege at the EC2 instance, SSM document, RDS resource, ALB, target group, listener, hosted zone, and environment levels.
- Require stronger authorization and MFA for production actions.
- Implement role-based access control and optional two-person approval.
- Require explicit confirmation for production, ALB, and DNS actions.
- Encrypt data in transit and at rest.
- Store application secrets in an approved secrets manager.
- Redact command output and logs.
- Never log credentials, cookies, WordPress salts, authorization headers, or database connection strings.
- Use signed or checksummed promotion artifacts.
- Protect against command injection, path traversal, unsafe archive extraction, and symbolic-link attacks.
- Restrict remote operations to versioned, reviewed scripts.
- Maintain audit records for every privileged operation and mapping override.
- Treat migration, routing, DNS, and rollback as potentially destructive operations.

## 11. Reliability and safety requirements

- Inventory updates must be staged and validated before replacing the active view.
- A failed discovery run must not erase the last known valid inventory or topology.
- Every inferred mapping must include evidence and freshness.
- All long-running operations must have durable state.
- Repeated requests must not execute the same production action twice.
- Jobs must have timeouts, heartbeats, retry limits, and cancellation behavior.
- Partial failures must identify the resource, site, hostname, or step that failed.
- Production activation must fail closed when required validation is unavailable.
- Backups must be verified as usable, not merely created.
- Concurrent promotions to the same site or conflicting shared target must be prevented.
- Operators must be warned when source, target, DNS, ALB, EC2, or RDS state changes after planning.
- External DNS waiting must survive application restarts and support periodic re-verification.
- DNS propagation must be observed from authoritative records and, where practical, multiple resolvers.

## 12. Suggested implementation phases

### Phase 1: Product and safety definition

- Confirm the account, region, ALBs, EC2 groups, RDS servers, and known exceptions.
- Define authoritative environment mappings and drift policy.
- Define promotion, database, approval, backup, rollback, and DNS policies.

### Phase 2: Local application baseline

- Application scaffold, authentication, role model, and database schema.
- Workspace configuration restricted to one account and region.
- Durable jobs, audit log, and mock AWS/SSM provider.

### Phase 3: Read-only AWS, SSM, and topology inventory

- IAM role validation.
- EC2 and SSM discovery.
- ALB, listener, rule, target group, certificate metadata, target health, and RDS discovery.
- Partial-permission handling and inventory dashboard.

### Phase 4: WordPress discovery and reconciliation

- Versioned discovery script.
- Site metadata collection and redaction.
- Web server, domain, document root, and safe database mapping.
- End-to-end traffic-path reconciliation.
- Drift detection for production domains on development infrastructure.
- Define and dry-run new-site provisioning plans without creating resources.

### Phase 5: Malware and readiness scanning

- Snapshot or isolated scanning workflow.
- Core integrity checks and initial malware engine.
- Findings, scan policy, expiration, and promotion gate.

### Phase 6: Promotion planning and dry runs

- Source-to-target mappings.
- Shared/dedicated topology-aware planning.
- Backup verification, dry runs, preflight checks, and approvals.
- DNS control classification and external request generation.
- No production traffic changes yet.

### Phase 7: Controlled promotion pilot

- Pilot idempotent new-site creation on approved development infrastructure before enabling direct production provisioning.
- Artifact packaging, database strategy, target staging, and smoke tests.
- Production ALB preparation and explicit cutover workflow.
- Begin with a non-critical site whose DNS is directly controlled in AWS.
- Validate rollback before adding externally managed domains.

### Phase 8: External DNS and production hardening

- External DNS request tracking and propagation observation.
- Mature RBAC, MFA, observability, alerts, retention, and runbooks.
- Disaster-recovery testing and security assessment.
- Gradual support for shared and dedicated production exceptions.

## 13. Initial MVP recommendation

The safest useful MVP should stop before automatic production mutation. It should provide:

- Single-account, single-region workspace configuration.
- EC2 and SSM connectivity inventory.
- Read-only ALB, target group, target health, and RDS inventory.
- WordPress site discovery.
- New-site request intake, placement preflight, provisioning plan, and dry run for both dev and prod targets.
- End-to-end domain-to-ALB-to-EC2-to-RDS mapping.
- Intended-versus-actual environment display.
- Drift detection, especially production domains on development infrastructure.
- DNS ownership classification.
- Malware and integrity reports.
- Dev-to-prod mapping, readiness checks, immutable promotion plan, and dry run.
- External DNS change-request instructions and tracking without automatic mutation.
- Complete audit history.

Automated production execution should follow only after topology discovery, scanning, restore, database policy, ALB validation, DNS handling, and rollback have been validated on representative sites. The first mutation pilot should use a low-criticality domain controlled directly in AWS.

## 14. Success metrics

Potential metrics include:

- Percentage of in-scope EC2 instances inventoried and online in SSM.
- Percentage of WordPress sites correctly discovered.
- Percentage of known domains with a verified end-to-end serving path.
- Percentage of sites with confirmed EC2 and RDS placement.
- Inventory and topology freshness.
- Number and age of production domains routed to development infrastructure.
- Number of ambiguous or contradictory environment mappings.
- Malware scan completion and false-positive rates.
- Percentage of promotions stopped safely during preflight.
- Median time in `awaiting external DNS`.
- Promotion success, rollback, downtime, and automation-related incident rates.
- Percentage of privileged actions with complete audit records.

## 15. Major risks

- Historical exceptions may make tags and naming unreliable.
- A production domain on a development ALB blurs security, availability, and change-control boundaries.
- Moving such a domain to the production ALB may require coordination, certificate preparation, and a delayed external DNS change.
- Public ALBs with private EC2 targets require correct security groups, health checks, listeners, and routing rules.
- Shared EC2 instances create blast-radius and concurrency concerns.
- Shared RDS servers make whole-instance restore unsafe for individual-site rollback.
- WordPress hosting layouts may differ significantly between instances.
- SSM Agent may be missing, offline, outdated, or blocked from its endpoints.
- Remote discovery may expose secrets if output is not rigorously controlled.
- Malware scanning may produce false positives or miss sophisticated threats.
- Production databases may contain live data that cannot safely be replaced.
- WordPress URL replacement can corrupt serialized data if implemented incorrectly.
- Plugins may maintain data outside standard WordPress paths or tables.
- Large uploads directories may make migration slow or costly.
- DNS TTL, external ownership, and certificate changes may create downtime.
- A compromised source instance could manipulate scan or discovery results.
- "One click" can hide consequential decisions unless plans and approvals remain visible.

## 16. Remaining open questions

### 16.1 Resolved (August 10, 2026)

- **Selective vs. full database replacement:** selective, implemented as a per-plan table/collection allow-list and deny-list (see §9.9). Not a generic merge engine.
- **Promotion meaning:** clone/synchronize into the target. The development copy is never auto-retired; retiring it is a separate, manual, later decision.
- **Virtual host identification:** a combination — ALB listener host rule is the primary signal, web-server virtual-host configuration is the confirming signal, and a manual override is always available when they disagree.
- **Approval model:** solo operator. A self-approval checkpoint (plan shown, explicit confirm) is still required before any production cutover executes. No two-person approval for launch.
- **Malware engine:** custom checks only for launch — WordPress core/plugin checksum diffing plus pattern/heuristic detection of webshells and obfuscated PHP. File-system scope only; database content scanning is out of scope for launch. Integrating a dedicated engine (ClamAV or a hosted API) is a fast-follow, not a launch blocker.
- **Application hosting:** runs as a standing service on an EC2 instance with an IAM instance role. No static AWS keys.
- **Production uploads:** assumed to change through live user activity. Media is synchronized, not overwritten, consistent with the selective-migration model.
- **Downtime / RPO / RTO (default, override if wrong):** target near-zero downtime via stage-then-cutover. RPO = last verified pre-promotion backup. RTO target = under 30 minutes for AWS-managed DNS rollback; externally managed DNS rollback time is bounded by the domain owner's lead time, not the tool.
- **Backup storage (default, override if wrong):** a dedicated, versioned S3 bucket. Routine backups retained 30 days; pre-promotion backups retained until explicitly pruned by the operator.

### 16.2 Still needed — provide at workspace setup (not guessed, not blocking design)

These are per-account facts, not product decisions. The setup wizard (§8.1) is designed to collect or confirm them at configuration time rather than requiring them now:

- AWS account ID and region.
- ARNs and listener configuration of the development and production ALBs (the wizard can list all ALBs in-region and ask you to identify them if not auto-obvious).
- Which EC2/RDS resources are authoritative dev/production, and which sites are shared vs. dedicated — this is discovery output (Phase 3-4), not a pre-answer.
- Which production domains currently point to the development ALB — this is the primary output of drift detection (§9.5), not a pre-answer.
- Which DNS zones are Route 53-hosted (auto-discoverable via the Route 53 API) vs. externally controlled (must be marked manually per domain).
- External DNS request owner, record format, and lead time per domain — captured per-domain during setup or first encounter; default assumption is ~1 business day per §2.5.
- Certificate coverage per domain — verified via discovery (ACM/cert inspection), not assumed upfront.
- Apache/Nginx and WP-CLI version consistency across instances — the discovery script must detect web-server type per instance and branch rather than assume uniformity; confirm this once real instances are inspected in Phase 3-4.

## 17. Foundational decisions

- Use SSM and IAM roles; do not expose SSH through the product.
- Use one account and one region as a hard workspace boundary.
- Model intended environment separately from observed serving and database placement.
- Treat domain, ALB, EC2, and RDS mappings as independently verifiable facts.
- Treat production domains on development infrastructure as explicit drift.
- Separate discovery, reconciliation, scanning, planning, staging, DNS waiting, activation, and validation.
- Require a fresh successful malware scan for the exact release being promoted.
- Use versioned, allow-listed scripts rather than arbitrary commands.
- Preserve the last valid inventory when discovery fails.
- Make backups and tested rollback mandatory before production automation.
- Begin with dry runs and a low-criticality AWS-managed domain.
- Present "one click" as one approved, observable workflow—not one unchecked command.

## 18. Launch plan — solo, AI-assisted, target August 31, 2026

### 18.1 Scope decision: new-site provisioning is deferred past launch

Section 8.2/9.4 (provisioning brand-new WordPress sites) is a full additional capability — idempotent resource creation, credential generation, collision detection across an independent code path. It is not required to get value from the tool: inventory, drift detection, scanning, and promotion of *existing* sites stand on their own. **Assumption: provisioning ships as a fast-follow after August 31, not in the initial launch.** Flag if this is wrong — if a new site genuinely must be created before end of month, say so now, because it changes the week-2/3 plan below.

### 18.2 What "launch" means by August 31

Code-complete and dry-run validated through Phase 7 (§12) for existing-site inventory, drift detection, scanning, and promotion — including one real, live cutover of a single low-criticality, AWS-managed-DNS site, executed only after that site's dry run and a security pass are clean. Phase 8 hardening (mature RBAC/MFA, external DNS request tracking for domains you haven't touched yet, DR testing) continues past the 31st as ongoing work, not a launch blocker.

**The one shortcut not on the table:** skipping the dry run before the first live cutover. Everything else in this plan can compress; that gate doesn't move even under deadline pressure, because the failure mode is a real production outage or data loss, not a missed date.

### 18.3 Week-by-week

**Week 1 (Aug 10–16) — Foundation and read-only inventory (Phases 1-3 of §12, compressed)**
Confirm AWS account/region, identify the two ALBs, stand up the EC2 host and IAM instance role. Scaffold the app: auth, RBAC skeleton, durable job framework, audit log, database schema. Build EC2/SSM/ALB/RDS read-only discovery. This week is mostly sequential — get it done fast so everything after has real data to work against.

**Week 2 (Aug 17–23) — WordPress discovery, drift, and scanning (Phases 4-5)**
WordPress discovery script and end-to-end traffic-path reconciliation — this is the highest-complexity, most bug-prone area (§15 risks), so it gets the most days. Malware/integrity scanning (core checksums + suspicious-pattern heuristics) can run in parallel once discovery has real file paths to scan.

**Week 3 (Aug 24–31) — Promotion planning, execution, dry run, first live cutover (Phases 6-7)**
Promotion plan builder (allow/deny table lists, backup/rollback points, DNS classification) mid-week. Execution state machine and validation checks (§9.8, §9.10) built directly against dry-run/staging mode — no public cutover capability until this is working. Dry-run the full flow end-to-end on the chosen low-criticality domain. Independent security pass (secrets handling, least privilege, audit completeness). If clean, execute the first live cutover on the 31st. If not clean, launch as "code-complete, cutover pending" rather than force it.

### 18.4 Splitting the work across Claude Pro, GPT Plus, and Antigravity

Running everything through one agent serializes work that doesn't need to be serial, and running everything through one *reviewer* means one model's blind spots are the only check on code that will touch production infrastructure.

- **Claude Code (Claude Pro) — primary driver.** Already has this PRD's full context. Use it for the core app: scaffold, discovery engine, topology/drift logic, promotion planner and execution engine. Keep it as the single owner of the main codebase so architecture stays coherent.
- **Antigravity — parallel, isolated workstreams.** Hand it self-contained pieces that don't need the main app's full context: the SSM discovery document/script (can be developed and tested against one real instance independently), the backup/snapshot automation. This keeps week 1-2 from being fully serial.
- **GPT Plus (ChatGPT) — independent second opinion on the two highest-risk code paths.** Before trusting it: (1) the traffic-path/drift-detection logic — a wrong drift signal could lead you to promote the wrong site or miss that a "production" domain is actually on dev infrastructure; (2) the promotion/rollback execution engine — this is the code that writes to production DNS, ALB, and databases. An independent model reviewing this code catches different mistakes than the model that wrote it, or than you reviewing your own agent's output under deadline pressure.

Sequence: build with Claude Code, hand the two risk areas to GPT for review before the dry run, use Antigravity wherever a task can be lifted off the critical path.
