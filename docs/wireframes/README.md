# WPFleet UI Wireframe Prototype

**Status:** Sprint 3 deliverable — the locked design reference for Sprints 4–8.
**Front door:** [`index.html`](index.html)

---

## What this is

A complete, clickable, static mockup of every screen in WPFleet. All 16 screens exist, each
built from a shared component library, each carrying realistic canned data drawn from the
real environment (`us-west-2`, ~65 sites across ~5 EC2 instances, `proddb.qiaws.edu`, a
mix of hardened and legacy runtime models).

Its purpose is to settle the UI **before** more screens get coded, so Sprints 4–8 build
against an approved design instead of inventing one per feature.

## What this is not

- **Not a functioning app.** There is no backend, no API, no database, no network access.
- **Not real data.** Every number, hostname, job ID and finding on these pages is invented
  for the mockup. `123456789012` is not a real account; `PP-2026-0043` is not a real plan.
- **Not a place to change behaviour.** Nothing here touches `frontend/` or `backend/`.
  The prototype deliberately reuses the app's existing palette rather than re-skinning it;
  the behaviour of the Sprint 1 pages is unchanged.

Every screen carries a fixed `WIREFRAME PROTOTYPE — canned data, no backend` banner across
the top so a reviewer can never mistake a mockup for the running app. The banner is static
markup in each file, not injected by JavaScript, so it survives a script failure.

---

## How to open it

Open [`docs/wireframes/index.html`](index.html) in any browser. Double-clicking the file
works — no server, no build step, no dependencies.

```bash
start docs/wireframes/index.html
```

Every asset is relative and on disk. The checker enforces that: no `http://`, no `https://`,
no protocol-relative `//`, no CDN, no web font, no external image. Inline SVG only.

> **A note on rendering harnesses.** Some embedded browser previews load a bare `file://`
> page as a snapshot that does not resolve relative assets, which makes the prototype look
> unstyled. That is the harness, not the prototype. If you hit it, serve the directory
> instead — path resolution is identical:
>
> ```bash
> python -m http.server 877 --directory docs/wireframes
> ```

---

## How to run the checker

```bash
python docs/wireframes/check_wireframes.py
```

Stdlib only, no dependencies. It must exit `0`. It prints one `PASS`/`FAIL` line per check
and a summary. Every Sprint 3 task ended by running it.

What it enforces:

| # | Check |
|---|---|
| 1 | Every `.html` file parses without raising |
| 2 | No file references an external URL — this is what keeps the prototype self-contained |
| 3 | Every `<link href>` and `<script src>` resolves to a file on disk |
| 4 | Every `<a href>` ending in `.html` resolves to a file that exists |
| 5 | Every file in `screens/` has `data-screen` on `<body>` |
| 6 | Every file in `screens/` contains the string `WIREFRAME PROTOTYPE` |
| 7 | Every file in `screens/` links `tokens.css`, `components.css`, `shell.css`, `components.js`, `shell.js` |
| 8 | No literal colour value anywhere outside `assets/tokens.css` |
| 9 | Every `var(--token)` used anywhere in the prototype is defined in `tokens.css` |

```bash
python docs/wireframes/check_wireframes.py --strict-nav
```

`--strict-nav` additionally requires that every route in `WF.NAV` has its screen file
present, and that no `.html` link written inside a JavaScript string is dead. Screens build
most of their markup as JS strings, so those links never reach the HTML parser — this is
the check that catches them. It is opt-in because mid-sprint a screen legitimately links a
screen a later task has not built yet; at sign-off it must pass.

The checker is verified in **both** directions. A deliberately broken screen — external CDN
link, missing asset, dead link, hex colour, no `data-screen`, no banner, no shared CSS, no
`shell.js` — trips all eight rules and exits `1`. A checker that only ever passes is worth
nothing.

---

## The rule this sprint exists to create

> **Sprints 4–8 reference a wireframe by name rather than designing a screen from scratch.**

When a task in a later sprint needs UI, it names the file:

> *"Implement the sites list per `docs/wireframes/screens/sites.html`."*

not

> *"Build a page listing sites with some filters."*

The wireframe is the specification for layout, states, vocabulary and copy. If the
implementation and the wireframe disagree, that is a defect in one of them — and it has to
be resolved deliberately, not by whichever was written second.

This also means **every screen already answers the questions that otherwise get invented
per-feature**: what the loading state looks like, what the empty state says, what happens on
a 403, which status vocabulary is legal, and where the operator has to make a decision. Flip
the state switcher at the bottom right of any screen through `default / loading / empty /
error / forbidden` — all five work on every screen.

---

## Component inventory

Full gallery, every component in every state: [`components.html`](components.html).
Source: [`assets/components.js`](assets/components.js) and
[`assets/components.css`](assets/components.css).

Each is a function on a global `WF` object returning an HTML string, written in the same
style as `frontend/js/components.js` so it ports into the app cheaply.

| Function | Purpose |
|---|---|
| `WF.statusBadge(status, label?)` | Colour-coded status pill. Handles all 17 promotion states plus job, step, inventory and connectivity statuses. |
| `WF.severityChip(severity)` | `critical` / `warning` / `info` / `resolved`, for scan and drift findings. |
| `WF.confidenceBadge(level)` | Traffic-path confidence — `high` / `medium` / `low` — with a bar indicator. |
| `WF.table({columns, rows, emptyMessage})` | The data table. Falls through to the empty state when `rows` is empty. Optional `rowHref` makes rows clickable. |
| `WF.card({title, value, subtitle, badge?, icon?, tone?})` | Dashboard stat tile. |
| `WF.alert(message, type, dismissible?)` | Banner — `info` / `success` / `warning` / `danger`. |
| `WF.stepTimeline(steps)` | Vertical timeline. Step statuses: `pending`, `running`, `completed`, `failed`, `skipped`. |
| `WF.emptyState({icon, title, message, actionLabel?})` | The no-data state, with its primary action. |
| `WF.modal({id, title, body, confirmLabel, danger?})` | Dialog, hidden by default. `WF.openModal(id)` / `WF.closeModal(id)`; Escape closes. |
| `WF.filterBar(filters)` | Filter row of selects and text inputs. |
| `WF.annotation(text)` | A wireframe note. Uses the `--anno-*` tokens, deliberately unlike any status colour so it can never be mistaken for real UI. |
| `WF.breadcrumb(items)` | Breadcrumb trail; the last item is always the current page. |

Also exported, so screens enumerate the fixed vocabularies instead of retyping them:
`WF.PROMOTION_STATES` (17), `WF.PROMOTION_STEPS` (17), `WF.DRIFT_TYPES` (9 types with their
fixed severities), `WF.SEVERITIES`, `WF.CONFIDENCE_LEVELS`, `WF.STATES`.

### Shared assets

| File | Role |
|---|---|
| `assets/tokens.css` | **The source of truth for the locked palette.** Extracted from `frontend/css/style.css` v1.0.0, plus severity, confidence, spacing, radius and annotation tokens. Every added colour aliases an existing ramp — no new hue. |
| `assets/components.css` | Styling for the 12 components. Contains no literal colour value. |
| `assets/components.js` | The 12 components and the fixed vocabularies. |
| `assets/shell.css` | Prototype banner, sidebar, top bar, content well, universal states, state switcher. |
| `assets/shell.js` | `WF.renderShell`, `WF.renderState`, `WF.initScreen`, and `WF.NAV` — the 10 routes from `frontend/index.html` rewritten for `file://` navigation. |

---

## How to propose a change to the locked design

The design is locked, not frozen. It changes in this order, and only in this order:

1. **Update the wireframe first.** Change `docs/wireframes/screens/<name>.html`. If the change
   is to a shared component, change `assets/components.*` and add the new state to
   `components.html` so the gallery stays a complete inventory.
2. **Re-run the checker.** `python docs/wireframes/check_wireframes.py` must exit `0`.
3. **Note it in `backend/tests/RESULTS.md`** — what changed, why, and which screens it affects.
4. **Then implement it** in `frontend/`.

Implementing first and back-filling the wireframe defeats the purpose: the wireframe stops
being a specification and becomes a stale screenshot, and the next sprint has nothing to
build against.

### Known follow-ups for Sprints 4–8

- `WF.table` has no per-row class hook. `screens/instances.html` greys its `absent` row with
  a screen-local `tr:has([data-status="absent"])` rule that selects on the badge the
  component already emits. Add a `rowClass` option to `WF.table` and drop the workaround.
- `--radius-md` is `8px` here and `6px` in `frontend/css/style.css`. The prototype value is
  the locked one; reconcile `style.css` when building against this design.

---

## Adding a screen

1. Copy [`_template.html`](_template.html) to `screens/<name>.html`.
2. Change four things: the `data-screen` attribute, the `<title>`, the canned-data block,
   and the `WF.initScreen({...})` call. Fix the three CSS links to `../assets/...`.
3. Build the layout from `WF.*` components. Screen-specific CSS goes in the file's own
   `<style>` block and must use tokens — the checker fails on any literal colour.
4. Add a card for it in `index.html`.
5. Run the checker.
