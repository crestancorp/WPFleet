# WPFleet — Sprint 3 Task Breakdown (UI Wireframes & Prototype Lock)

> **File-name note:** this file was originally created as `sprint2_tasks.md` and has been renamed to match its contents. It decomposes **Sprint 3** of [sprint_plan.md](sprint_plan.md) — the UI wireframe & prototype lock. Sprint 2 of that plan (feedback remediation) is already complete: see [sprint1_feedback_resolve.md](sprint1_feedback_resolve.md) and [status.md](status.md).

**Goal of this sprint:** lock the complete UI surface as a static clickable prototype before any more screens are coded, so Sprints 4–8 build against an approved design instead of inventing one per feature.

**15 tasks.** Each is self-contained: it names the exact files to read, the exact files to create, the exact content required, a mechanical verification step, and an idempotency check. **Pick one task, do it fully, stop.** You do not need to read any other task.

---

## Standing rules — read these once, they apply to every task

1. **Never modify `frontend/` or `backend/`.** This sprint produces mockups only, in `docs/wireframes/`. `sprint_plan.md` Sprint 3 explicitly excludes re-skinning the Sprint 1 pages; their behaviour must not change. If a wireframe reveals a functional gap in an existing page, write it in the task's RESULTS.md row and move on.
2. **No build step, no framework, no external assets.** Plain HTML + CSS + vanilla JS, matching `technical_decisions.md` §1. Every screen must open correctly from `file://` with no network access. No CDN links, no web fonts, no external images. Inline SVG only.
3. **Canned data is inline.** Each screen file carries its own sample data in its own `<script>` block. Do not create a shared data file — that would make two tasks edit the same file and conflict.
4. **Three shared assets, created once, then read-only.** `assets/tokens.css` (T1), `assets/components.css` + `assets/components.js` (T2), `assets/shell.js` (T3). Tasks T4–T14 **link** these and must not edit them. If a screen genuinely needs a new shared component, add it to the screen's own `<style>` block and note it in RESULTS.md for a follow-up.
5. **Every task ends by running the checker** (created in T3): `python docs/wireframes/check_wireframes.py`. It must exit 0.
6. **Every task ends by appending one row** to `backend/tests/RESULTS.md`, using the existing pipe-table format. Wireframe tasks have no pytest run — put the checker command in the Command column and the manual checklist result in Notes.
7. **Do not run the backend test suite** for these tasks. Nothing here touches Python. (T15 is the exception — it confirms the suite is still green before sign-off.)
8. **Commit per task**, message prefixed with the task ID, e.g. `T7: sites list and site detail wireframes`.

### Fixed vocabularies — copy these exactly, do not invent variants

**Promotion states (17, PRD §9.8 — normative, already implemented in `backend/app/jobs/state_machine.py`):**
`draft`, `awaiting_scan`, `awaiting_approval`, `approved`, `queued`, `running`, `target_ready`, `awaiting_dns_submission`, `awaiting_external_dns`, `observing_dns`, `post_cutover_validation`, `failed`, `rollback_required`, `rolling_back`, `rolled_back`, `completed`, `cancelled`

**Promotion execution steps (17, run *inside* the `running` state — `implementation_plan.md` §7.3):**
`lock_source`, `verify_scan`, `validate_target`, `backup_target_files`, `backup_target_db`, `package_source`, `export_source_db`, `stage_files`, `import_database`, `transform_config`, `configure_runtime`, `validate_staged`, `activate`, `reload_services`, `post_activation_check`, `dns_check`, `post_cutover_validation`

**Drift types (9, `implementation_plan.md` §4.3):**
| Type | Severity |
|---|---|
| `prod_on_dev_alb` | critical |
| `prod_on_dev_ec2` | critical |
| `prod_on_dev_rds` | critical |
| `dev_on_prod` | warning |
| `no_alb_rule` | warning |
| `unhealthy_target` | warning |
| `cert_missing` | warning |
| `dns_mismatch` | warning |
| `stale_evidence` | info |

**Traffic-path confidence:** `high` (all layers resolved and consistent) · `medium` (some layers inferred) · `low` (gaps or contradictions)

**Domain classes:** `primary-dev`, `primary-prod`, `alternate`, `validation`

---

## Task map

| # | Task | Creates | Depends on |
|---|---|---|---|
| T1 | Design tokens | `assets/tokens.css` | — |
| T2 | Component library + gallery | `assets/components.css`, `assets/components.js`, `components.html` | T1 |
| T3 | Page shell, universal states, checker | `assets/shell.js`, `assets/shell.css`, `check_wireframes.py`, `_template.html` | T2 |
| T4 | Login + MFA challenge | `screens/login.html`, `screens/mfa.html` | T3 |
| T5 | Workspace setup wizard | `screens/setup.html` | T3 |
| T6 | Dashboard | `screens/dashboard.html` | T3 |
| T7 | EC2 instances | `screens/instances.html` | T3 |
| T8 | Sites list + site detail | `screens/sites.html`, `screens/site-detail.html` | T3 |
| T9 | Topology + drift | `screens/topology.html` | T3 |
| T10 | Scans | `screens/scans.html` | T3 |
| T11 | Backups + restore | `screens/backups.html` | T3 |
| T12 | Promotions list + create plan | `screens/promotions.html`, `screens/promotion-create.html` | T3 |
| T13 | Plan review + promotion detail | `screens/promotion-review.html`, `screens/promotion-detail.html` | T3 |
| T14 | Jobs + audit log | `screens/jobs.html`, `screens/audit.html` | T3 |
| T15 | Prototype index + sign-off | `index.html`, `README.md` | T4–T14 |

**T4–T14 are independent of each other** and may be done in any order, or in parallel, once T3 is complete. Each touches only its own new files.

---

# T1 — Design tokens

**Delivers:** the single colour/spacing/typography vocabulary every later screen consumes.
**Depends on:** nothing.

**Read first (only these):**
- `frontend/css/style.css` lines 1–140 (the `:root` block). This is the existing, already-shipped token set — the prototype must match the live app, not invent a new palette.

**Creates:** `docs/wireframes/assets/tokens.css`

**Spec.** Copy the `:root` custom properties from `frontend/css/style.css` into the new file, then add what the prototype needs and the live app does not yet have:

1. **Carry over unchanged** (do not rename, do not re-pick colours): `--font-sans`, `--font-mono`, all `--bg-*`, `--text-*`, `--border-*`, `--primary-*`, and all `--status-{success,warning,danger,info,neutral}-{bg,text,border,dot}`.
2. **Add severity tokens** for scan and drift findings, mapped onto the existing status colours so nothing new is invented:
   - `--severity-critical-*` → reuse the danger ramp
   - `--severity-warning-*` → reuse the warning ramp
   - `--severity-info-*` → reuse the info ramp
   - `--severity-resolved-*` → reuse the neutral ramp
3. **Add confidence tokens**: `--confidence-high-*` (success ramp), `--confidence-medium-*` (warning ramp), `--confidence-low-*` (danger ramp).
4. **Add a spacing scale**: `--space-1` `4px` through `--space-8` `48px`, and radius `--radius-sm` `4px`, `--radius-md` `8px`, `--radius-lg` `12px`.
5. **Add a wireframe annotation token set** — the prototype needs a visually distinct way to mark "this is a mockup note", so reviewers never mistake an annotation for real UI: `--anno-bg`, `--anno-border`, `--anno-text` in a muted amber that is not used by any status.
6. At the top of the file, a comment block stating: this file is the source of truth for the locked design; it was extracted from `frontend/css/style.css` v1.0.0; changing a token here means changing it in the app too.

**Development sequence:**
1. Create `docs/wireframes/assets/` .
2. Write `tokens.css` per the spec above.
3. Create a scratch HTML file that renders one swatch per token, open it, and confirm no token resolves to blank/black-by-default. Delete the scratch file.
4. Append the RESULTS.md row.

**Verify:** `grep -c "^\s*--" docs/wireframes/assets/tokens.css` returns at least 60. No `@import` and no `url(` pointing off-disk.

**Idempotency check:** `docs/wireframes/assets/tokens.css` exists and contains `--confidence-high-bg`. If so, this task is done — verify the checks above and stop.

**Record:** `| <date> | Task T1 | manual — swatch render | - | - | Extracted N tokens from frontend/css/style.css into docs/wireframes/assets/tokens.css; added severity, confidence, spacing, radius and annotation tokens |`

**Done when:** the file exists, has ≥60 tokens, and every added token reuses an existing colour ramp rather than introducing a new hue.

---

# T2 — Component library and gallery

**Delivers:** every reusable UI part, plus a gallery page that shows each one in every state. The gallery *is* the component inventory `sprint_plan.md` asks for.
**Depends on:** T1.

**Read first (only these):**
- `docs/wireframes/assets/tokens.css` (from T1)
- `frontend/js/components.js` (299 lines — the 7 components already implemented: `renderStatusBadge`, `renderDriftBadge`, `renderTable`, `renderCard`, `renderAlert`, `renderJobProgress`, `renderEmptyState`)

**Creates:** `docs/wireframes/assets/components.css`, `docs/wireframes/assets/components.js`, `docs/wireframes/components.html`

**Spec.** Port the 7 existing components and add 5 the later screens need. Each component is a function on a global `WF` object returning an HTML string, mirroring the existing `Components.*` style so the code transfers to `frontend/js/components.js` cheaply in Sprints 4–8.

Required components:

| Function | Notes |
|---|---|
| `WF.statusBadge(status, label?)` | Must handle every value in the promotion-state list above, plus `pending`, `running`, `completed`, `failed`, `cancelled`, `online`, `offline`, `absent`, `stale`, `proposed`, `confirmed`, `unknown` |
| `WF.severityChip(severity)` | `critical` / `warning` / `info` / `resolved` |
| `WF.confidenceBadge(level)` | `high` / `medium` / `low` |
| `WF.table({columns, rows, emptyMessage})` | Column defs `{key, label, render?, width?}`; renders the empty state when `rows` is empty |
| `WF.card({title, value, subtitle, badge?, icon?})` | Dashboard stat tile |
| `WF.alert(message, type, dismissible?)` | `info` / `success` / `warning` / `danger` |
| `WF.stepTimeline(steps)` | Vertical timeline. Each step `{name, label, status, detail?}`. Status → marker: `pending` grey circle, `running` blue pulsing dot, `completed` green check, `failed` red X, `skipped` grey dash |
| `WF.emptyState({icon, title, message, actionLabel?})` | |
| `WF.modal({id, title, body, confirmLabel, danger?})` | Hidden by default; `WF.openModal(id)` / `WF.closeModal(id)` toggle it |
| `WF.filterBar(filters)` | Each filter `{id, label, type: 'select'\|'text', options?}` |
| `WF.annotation(text)` | Renders a wireframe note using the `--anno-*` tokens. Visually unmistakable as a mockup annotation |
| `WF.breadcrumb(items)` | `[{label, href?}]` |

`components.html` renders every component under a heading, in **every** state — all 17 promotion states for `statusBadge`, all 4 severities, all 3 confidence levels, a populated table and an empty one, a timeline with a mix of all five step statuses, an open and a closed modal.

**Development sequence:**
1. Write `components.css` — styling for all 12, using only T1 tokens. No hardcoded hex values.
2. Write `components.js` — the 12 functions on a global `WF`. No dependencies.
3. Write `components.html` — links `tokens.css`, `components.css`, `components.js`; renders the full gallery.
4. Open `components.html` in a browser. Confirm every component renders, the modal opens and closes, and there are zero console errors.
5. Append the RESULTS.md row.

**Verify:** `grep -c "WF\." docs/wireframes/assets/components.js` shows all 12 defined. `grep -i "#[0-9a-f]\{3,6\}" docs/wireframes/assets/components.css` returns **nothing** (all colour must come from tokens).

**Idempotency check:** `docs/wireframes/components.html` exists and `grep -c "WF.stepTimeline" docs/wireframes/assets/components.js` ≥ 1. If so, verify and stop.

**Record:** `| <date> | Task T2 | manual — gallery render | - | - | 12 components in docs/wireframes/assets/components.{css,js}; components.html gallery renders each in every state (17 promotion statuses, 4 severities, 3 confidence levels, empty + populated table, 5 step statuses); zero hardcoded colours |`

**Done when:** the gallery shows all 12 components in all states, with no console errors and no hardcoded colours.

---

# T3 — Page shell, universal states, and the checker

**Delivers:** the frame every screen sits in, the four states every screen must show, and the mechanical verification every later task runs.
**Depends on:** T2.

**Read first (only these):**
- `frontend/index.html` (the existing sidebar markup and its 10 `#/` routes)
- `docs/wireframes/assets/components.js` (from T2)

**Creates:** `docs/wireframes/assets/shell.css`, `docs/wireframes/assets/shell.js`, `docs/wireframes/_template.html`, `docs/wireframes/check_wireframes.py`

**Spec.**

**1. Shell** (`shell.js` + `shell.css`) — `WF.renderShell({active, title, breadcrumb, actions})` injects:
- The sidebar from `frontend/index.html`, preserving its existing groups and all 10 routes (`#/`, `#/setup`, `#/instances`, `#/sites`, `#/topology`, `#/scans`, `#/backups`, `#/promotions`, `#/jobs`, `#/audit`), but with `href` rewritten to the sibling screen file (e.g. `sites.html`) so the prototype is clickable from `file://`.
- A top bar: breadcrumb, page title, right-aligned action-button slot, and a workspace chip reading `123456789012 · us-west-2`.
- A **persistent prototype banner** at the very top reading `WIREFRAME PROTOTYPE — canned data, no backend`. Every screen must carry it so a reviewer can never mistake a mockup for the running app.

**2. Universal states** — `WF.renderState(kind)` for the four states every screen must be able to show, since `sprint_plan.md` requires them per screen:
- `loading` — skeleton rows
- `empty` — no data yet, with the relevant primary action
- `error` — request failed, with a Retry action
- `forbidden` — 403/401, "you do not have permission", pointing at the operator role

**3. `_template.html`** — the skeleton every screen task copies. Links the three shared CSS files and two shared JS files, has a `<div id="page">`, a `data-screen="<name>"` attribute on `<body>`, an inline `<script>` block marked `// ---- canned data ----`, and a state-switcher control (a small fixed-position `<select>` with options `default / loading / empty / error / forbidden`) so a reviewer can flip any screen into any state.

**4. `check_wireframes.py`** — a dependency-free Python script (stdlib only) that walks `docs/wireframes/` and asserts, printing one PASS/FAIL line per check and exiting non-zero on any failure:
- Every `.html` file parses (`html.parser`) without raising.
- No file references an external URL: no `http://`, `https://`, or `//` in `src=`/`href=` except in-page anchors. This enforces the self-contained rule.
- Every `<link href>` and `<script src>` resolves to a file that exists on disk.
- Every `<a href>` ending in `.html` resolves to a file that exists (catches dead nav links).
- Every file in `screens/` has a `data-screen` attribute on `<body>`.
- Every file in `screens/` contains the string `WIREFRAME PROTOTYPE`.
- Every file in `screens/` links `tokens.css`, `components.css`, `shell.css`.
- Report a summary line: `N screens checked, M checks passed`.

The script must pass when only `_template.html` and `components.html` exist, so T3 itself can verify.

**Development sequence:**
1. Write `shell.css` and `shell.js`.
2. Write `_template.html`.
3. Write `check_wireframes.py`.
4. Run `python docs/wireframes/check_wireframes.py` — must exit 0.
5. Open `_template.html`, flip the state switcher through all five values, confirm each renders.
6. Append the RESULTS.md row.

**Verify:** `python docs/wireframes/check_wireframes.py` exits 0. `_template.html` opens from `file://` with a working sidebar and zero console errors.

**Idempotency check:** `docs/wireframes/check_wireframes.py` exists and exits 0. If so, verify and stop.

**Record:** `| <date> | Task T3 | python docs/wireframes/check_wireframes.py | - | 0 | Shell with the 10 existing nav routes rewritten for file:// navigation, persistent prototype banner, 4 universal states (loading/empty/error/forbidden), _template.html with a state switcher, and a stdlib-only checker enforcing self-containment, asset resolution, dead-link detection and per-screen conventions |`

**Done when:** the checker exits 0 and the template renders all five states.

---

# Screen tasks — T4 to T14

**All of these share the same recipe.** Read it once, then follow the per-task spec.

**Read first, for every screen task (only these):**
- `docs/wireframes/_template.html`
- `docs/wireframes/assets/components.js`

**Development sequence, for every screen task:**
1. Copy `_template.html` to each screen path listed in the task.
2. Set `data-screen`, the page title, and the breadcrumb.
3. Write the canned data into the `// ---- canned data ----` block. Use realistic values drawn from `technical_decisions.md` §6 — region `us-west-2`, ~65 sites across ~5 instances, prod DB `proddb.qiaws.edu`, a mix of hardened and legacy runtime models. Realistic data is what makes a wireframe reviewable; `foo`/`bar` is not.
4. Build the layout using `WF.*` components only. Add screen-specific CSS in the file's own `<style>` block, using T1 tokens, never hardcoded colours.
5. Wire the state switcher so all five states render for this screen.
6. Add `WF.annotation(...)` notes wherever a decision needs operator sign-off (see each task's "Annotate" list).
7. Run `python docs/wireframes/check_wireframes.py` — must exit 0.
8. Open the screen from `file://`, click every control, confirm zero console errors.
9. Append the RESULTS.md row.
10. Commit.

**Idempotency check, for every screen task:** every file the task lists under **Creates** exists and the checker exits 0. If so, verify and stop.

**Done when, for every screen task:** the checker exits 0, all five states render, every interactive control does something visible, and the annotate list is covered.

---

## T4 — Login and MFA challenge

**Creates:** `screens/login.html`, `screens/mfa.html`

**Spec.**
- **login.html** — centred card, no sidebar (override the shell). Username, password, Sign In. Error state showing the generic failure message the app actually returns: `Invalid username or password`. A note that this same message covers wrong password, unknown user, and locked account.
- **mfa.html** — 6-digit TOTP entry, "Enter the code from your authenticator app", Verify and Back. Error state for an invalid code. Lockout state showing that repeated failures lock the account for 15 minutes.

**Annotate:** that the JWT is held in memory only and never in `localStorage`; that failed attempts are audited with the client IP; that five consecutive failures trigger a 15-minute lockout.

---

## T5 — Workspace setup wizard

**Creates:** `screens/setup.html`

**Spec.** A 5-step wizard with a visible step indicator, covering PRD §8.1 exactly:
1. **Account & region** — AWS account ID, region (single-select). Note that this is a hard boundary: one account, one region per workspace.
2. **Permission check** — runs a read-only IAM check; results table of service → action → OK/missing. Show a populated permission-gap state with a copy-pasteable IAM policy snippet, since that is what the app now emits.
3. **Identify ALBs** — list all discovered ALBs, ask the operator to mark which is dev and which is prod.
4. **Confirm classifications** — table of discovered EC2 and RDS with proposed `intended_role` and a confirm control. Show one ambiguous row proposed as `unknown` to make the point that the heuristic does not guess.
5. **DNS zones** — per-zone marking as `aws-managed` / `external` / `unknown`.

Plus a **Review & finish** panel listing everything captured.

**Annotate:** that resources outside the configured account/region are rejected, not imported; that permission gaps are recorded rather than blocking setup.

---

## T6 — Dashboard

**Creates:** `screens/dashboard.html`

**Spec.** Must cover **all 14 bullets of PRD §9.11** — this is the acceptance bar, so build a panel for each:
1. Workspace account + region summary
2. EC2 and SSM coverage (X of Y instances online)
3. Dev and prod ALB health
4. Site inventory grouped by intended environment and actual placement
5. Shared vs dedicated EC2/RDS view
6. End-to-end domain routing summary
7. Environment drift and unresolved mappings (critical count prominent)
8. Sites with outdated or failed discovery
9. Malware findings and scan status
10. Promotion readiness and approval queue
11. Jobs awaiting an external DNS change
12. New-site requests / provisioning progress — render this panel as **deferred**, per PRD §18.1, with an annotation saying provisioning is a post-launch fast-follow
13. Current and historical jobs, failures needing attention
14. Recent audit history

Top row: stat tiles via `WF.card`. Below: a responsive grid of panels. Critical drift must be the most visually prominent element on the page.

**Annotate:** panel 12 as deferred; that counts refresh by polling, not WebSockets.

---

## T7 — EC2 instances

**Creates:** `screens/instances.html`

**Spec.** Table: Instance ID, Name tag, State, SSM status badge, Intended role, Placement type, Confirmed, Last seen. Filters: role, SSM status, confirmation status. Actions: "Run Infrastructure Discovery" button, per-row "Confirm Classification" opening a modal with intended role, placement type and a confirm checkbox.

Must show, because these are real behaviours the backend now has:
- A **queued** discovery job — the trigger returns `202` and the runner picks it up, so the first state a user sees is `pending`, not `running`.
- An **absent** row: an instance no longer returned by AWS, greyed out with an `absent` badge, explicitly **not** deleted.
- A **permission-gap banner** listing missing IAM actions with a copy-pasteable policy.

**Annotate:** that discovery never deletes inventory; that a permission gap completes the run with gaps recorded rather than failing it.

---

## T8 — Sites list and site detail

**Creates:** `screens/sites.html`, `screens/site-detail.html`

**Spec.**
- **sites.html** — table: Site slug, Display name, Environment (intended), Instance, Domains, WP version, Runtime model, Status, Confirmed. Filters: environment (dev/prod/all), instance, confirmation status. Row click → `site-detail.html`. Include ~12 rows spanning both shared and dedicated instances.
- **site-detail.html** — sections, using the real `WordPressSite` field names:
  - **Identity**: `site_slug`, `doc_root`, `status`, `discovered_at`, confirmed state
  - **Runtime**: `runtime_model` (hardened/legacy), `php_version`, `fpm_socket`, `fpm_user`, `apache_vhost_path`
  - **WordPress**: `wp_version`, `multisite`, `table_prefix`, active theme, plugin list with versions and active flags
  - **Database**: `db_name`, `db_user`, `db_host` — and a visible note that **no credentials are ever shown or stored**, per PRD §9.3
  - **Domains**: table of `domain_name`, `domain_class` (one of the four classes), `is_apex`, `ssl_status`
  - **Instance**: linked summary
  - **Discovery warnings**: e.g. vhost matched by document root but hostname absent from `ServerName`
  - Actions: Edit operator-editable fields, Confirm proposed data

**Annotate:** that discovery proposes and the operator confirms; that confirmed values are never silently overwritten by a later run.

---

## T9 — Topology and drift

**Creates:** `screens/topology.html`

**Spec.** Two stacked regions.

**Traffic-path table** — one column per layer, in order: Domain → DNS target → ALB → Listener/Rule → Target group → EC2 → VHost → Doc root → RDS. Each row carries a `WF.confidenceBadge`. Filter: all / drifted only. Include at least one `high`, one `medium` (a layer inferred), and one `low` (a contradiction) row.

**Drift findings panel** — grouped by severity, critical first, using all 9 drift types from the vocabulary table above. Each finding shows type, affected domain/site, plain-language description, the evidence behind it, and first/last detected. Each has a Resolve action opening a modal with a required reason field.

At least one finding must be `prod_on_dev_alb` — a production domain on the development ALB is the headline drift case in PRD §15 and the main reason this screen exists.

**Annotate:** that ambiguous evidence is surfaced for review rather than guessed (PRD §8.4.5); that severity drives ordering.

---

## T10 — Scans

**Creates:** `screens/scans.html`

**Spec.** Per-site scan view: site selector, "Run Scan" with a type selector covering the four scan types (`core_checksums`, `plugin_integrity`, `suspicious_php`, `permissions`), latest scan status with severity counts, and scan history.

Findings table: severity chip, category, file path, description, evidence summary, and a false-positive toggle per finding. Include a realistic webshell finding under `wp-content/uploads/` and a core-checksum mismatch.

Must also show the **scan-expiry gate**: a panel stating this site's scan is expired and therefore blocks production promotion, since that is a real precondition of the promotion planner.

**Annotate:** the scan engine and signature version are recorded per run (PRD §8.5.4); a failed or expired scan blocks promotion unless an exception is recorded.

---

## T11 — Backups and restore

**Creates:** `screens/backups.html`

**Spec.** Per-site backup history: date, type (files / database / both), size, S3 key, checksum (truncated), status, verified flag. Actions: Create Backup with a type selector, Verify per backup, Restore per backup.

The **Restore modal is the important part** — it is a destructive action, so it must show exactly what will be overwritten: target site, doc root, database name, the rollback path that will be created first, and a typed confirmation. Include a checksum-mismatch state where Restore is disabled with the reason shown.

**Annotate:** restore always backs up current state first; checksums are verified before anything is touched; database passwords never appear in a command line.

---

## T12 — Promotions list and plan builder

**Creates:** `screens/promotions.html`, `screens/promotion-create.html`

**Spec.**
- **promotions.html** — table: plan ID, source site, target, direction (`dev_to_prod` / `prod_to_dev`), status badge (from the 17-state vocabulary), created, last updated. Filter by status and direction. Rows covering at least 6 different states, including `awaiting_external_dns` and `rollback_required`.
- **promotion-create.html** — the plan builder form:
  - Source site (filtered by environment), target site (filtered to the opposite), direction auto-derived and shown read-only
  - Database strategy: Full replace / Selective. When Selective, a table allow/deny list pre-populated with standard WordPress tables plus a couple of plugin tables
  - Media strategy selector
  - File exclusion patterns
  - "Generate Plan" → leads to plan review

**Annotate:** the plan becomes immutable once approved, and any material change requires a new plan; `prod_to_dev` needs no scan and no approval gate, `dev_to_prod` needs both.

---

## T13 — Plan review and promotion detail

**Creates:** `screens/promotion-review.html`, `screens/promotion-detail.html`

**Spec.**
- **promotion-review.html** — the immutable plan, read-only. Source and target side by side. A **precondition checklist** with pass/fail per item: fresh non-expired scan, target SSM online, sufficient disk space, no other active promotion, certificate covers the target domains, backup plan defined, rollback plan defined. Actions: Approve (opens an MFA prompt modal for `dev_to_prod`), Execute, Dry Run. Show one failing precondition so the blocked path is visible.
- **promotion-detail.html** — the live execution view:
  - Large status badge showing the current state from the 17-state list
  - `WF.stepTimeline` with **all 17 execution steps** in order, mixing statuses: several `completed`, one `running`, the rest `pending`
  - A dry-run variant where `activate`, `reload_services`, `post_activation_check`, `dns_check` and `post_cutover_validation` show as `skipped`
  - Cancel and Rollback actions, each with a confirmation modal
  - An **external DNS panel**, shown in the `awaiting_external_dns` state: the exact record change to request, the owner, expected lead time, a "Mark as Submitted" action, and live propagation-check status
  - A note that the view polls every 3 seconds

**Annotate:** that a job never reaches `completed` merely because files and a database were copied — the observed production hostname must reach the approved path and pass validation (PRD §9.8); that rollback is only reachable once mutations have begun.

---

## T14 — Jobs and audit log

**Creates:** `screens/jobs.html`, `screens/audit.html`

**Spec.**
- **jobs.html** — current and historical jobs: ID, type, status, initiated by, created, duration, heartbeat age. Expandable per-job step list. A "failures requiring attention" section at the top. A **permission-gaps panel** rendering the structured gaps the job now records, with a copy-pasteable IAM policy block. Include one job recovered on restart, showing the `Server restarted during job execution` reason.
- **audit.html** — filters: actor, action, resource type, date range. Table: timestamp (UTC with explicit offset), actor, action, resource type, resource ID, IP address, details. Export as JSON and as CSV.

Seed the audit rows with real action names the app emits: `auth.login`, `auth.login_failed`, `auth.login_locked`, `auth.mfa_verify`, `auth.password_changed`, `instance.confirm`, `workspace.config_updated`, `job.completed`.

**Annotate:** the audit log is append-only — no edit or delete control may appear anywhere on this screen; timestamps are always UTC with an explicit offset.

---

# T15 — Prototype index and operator sign-off

**Delivers:** the front door to the prototype and the recorded sign-off that locks the design.
**Depends on:** T4–T14 all complete.

**Read first (only these):**
- `docs/wireframes/check_wireframes.py`
- the list of files in `docs/wireframes/screens/`

**Creates:** `docs/wireframes/index.html`, `docs/wireframes/README.md`

**Spec.**

**1. `index.html`** — a screen menu grouped the way the sidebar is grouped (Overview · Fleet & Infrastructure · Operations · Promotion · System). One card per screen with its name, a one-line purpose, and a link. A header stating this is the locked design reference for Sprints 4–8. A checklist section listing every screen with a sign-off checkbox.

**2. `README.md`** — covering:
- What this prototype is and, explicitly, what it is not (no backend, canned data, not a functioning app)
- How to open it (`docs/wireframes/index.html` in any browser; no server needed)
- How to run the checker
- The rule that **Sprints 4–8 reference a wireframe by name rather than designing a screen from scratch** — the entire point of this sprint
- The component inventory, listing all 12 with a one-line purpose each and a pointer to `components.html`
- How to propose a change to the locked design: update the wireframe first, re-run the checker, note it in RESULTS.md, then implement

**Development sequence:**
1. Write `index.html` linking every screen file that exists.
2. Write `README.md`.
3. Run `python docs/wireframes/check_wireframes.py` — exits 0, and its screen count matches the number of files in `screens/`.
4. Walk the whole prototype end to end from `index.html`, following every link, flipping every screen through all five states. Fix any dead link or console error.
5. Confirm the backend suite is still green — nothing in this sprint should have touched it: `cd backend && python -m pytest -q` should report the same count as the Sprint 2 close-out (581 passed).
6. Record the operator sign-off in RESULTS.md. **If the operator has not actually reviewed it, record it as pending — do not record a sign-off that did not happen.**
7. Update `status.md`: mark Sprint 3 complete, note Sprint 4 (WordPress discovery) as next.
8. Commit.

**Verify:** every screen is reachable from `index.html`; the checker exits 0; the backend suite still reports 581 passed.

**Idempotency check:** `docs/wireframes/index.html` exists, links every file in `screens/`, and the checker exits 0.

**Record:** `| <date> | Task T15 | python docs/wireframes/check_wireframes.py ; cd backend && python -m pytest -q | 581 | 0 | Prototype index and README complete; N screens reachable and walked end to end in all 5 states; backend suite unchanged at 581 passed confirming this sprint touched no application code; operator sign-off: <RECORDED / PENDING> |`

**Done when:** the full prototype is navigable, the checker exits 0, the backend suite is unchanged, and the sign-off is recorded honestly.

---

## Sprint 3 exit criteria (from `sprint_plan.md`)

- [ ] Operator walks the prototype end to end and signs off; sign-off recorded in RESULTS.md **(T15)**
- [ ] Every subsequent UI task can reference a wireframe by name rather than describing a screen from scratch **(T15 README)**
- [ ] No change to `frontend/` or `backend/` — verified by the unchanged 581-test suite **(T15)**
