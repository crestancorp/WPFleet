# WPFleet — Development Plan

> [!IMPORTANT]
> **The week-by-week calendar in this document has been superseded by [sprint_plan.md](sprint_plan.md).**
> That file is the authoritative schedule for all sprints. This document retains the milestone→phase mapping and the risk-management principles, which still apply.

**Based on:** `implementation_plan.md`, `technical_decisions.md`, and the PRD.
**Resource:** 1 solo developer / AI-assisted

---

## Why the calendar changed

The original plan compressed Phases 0–8 into three fixed weeks (Aug 10–31, 2026) with the management EC2 provisioned on day one and real-AWS dry-runs used as the integration test throughout. Two things changed:

1. **Sprint 1 rescoped and reordered.** `sprint1.md` deferred management-EC2 provisioning and built Phases 0.2/1/2 locally instead, with an explicit test loop attached to every task. That rescope is documented and was delivered — 333 backend tests passing.
2. **All real-AWS work is now concentrated at the end of the project** (sprint_plan.md Sprints 9–10): provisioning, deployment, live discovery, dry run, and cutover. Sprints 2–8 run entirely against canned fixtures and a mock AWS/SSM provider, the approach PRD §12 Phase 2 already anticipates. This is a recorded amendment to `technical_decisions.md` §8.

Calendar weeks were the wrong unit for the observed pace anyway — Sprint 1's 20 tasks completed in a day. `sprint_plan.md` sizes work in focused-work days instead.

---

## Milestone → phase → sprint mapping

The original milestones survive; only their sequencing moved.

| Original milestone | Implementation phases | Now delivered in |
|---|---|---|
| 1.1 Project scaffold | 0.2, 1 | Sprint 1 ✅ |
| 1.1 Management EC2 provisioning | 0.1 | **Sprint 9** (moved to the end) |
| 1.2 AWS infrastructure discovery | 2 | Sprint 1 ✅ |
| 1.3 WordPress discovery | 3 | Sprint 4 (executor already built in Sprint 1) |
| 2.1 Traffic path mapping & drift | 4 | Sprint 5 |
| 2.2 Malware & integrity scanning | 5 | Sprint 6 |
| 2.3 Standalone backup & restore | 6 | Sprint 6 |
| 3.1 Promotion state machine & scripts | 7.1–7.3 | Sprint 7 |
| 3.2 Prod→Dev sync | 7.4 | Sprint 8 |
| 3.3 Testing, hardening & cutover | 8.1–8.3 | Sprint 8 |
| Launch day (dry run + live cutover) | 8.4–8.5 | Sprint 10 |

Two additions with no original milestone:

- **Sprint 2 — feedback remediation.** Closes `sprint1_feedback.md`, including unauthenticated API endpoints and secret-redaction gaps. Gates all further feature work.
- **Sprint 3 — UI wireframe & prototype lock.** Locks every screen as a static clickable prototype before Sprints 4–8 code them, so the UI is designed once rather than per-feature.

---

## Risk management & flexibility

These principles are unchanged and still govern the project.

- The August 31 target is explicitly **not a hard deadline**. `technical_decisions.md` §7: build it right rather than cut corners.
- If timeline pressure occurs, **UI polish is sacrificed first** — the Sprint 3 prototype makes that trade cheaper, since the design is locked independently of its implementation fidelity.
- The **dry run before the first live cutover is a non-negotiable gate**. It cannot be skipped under any circumstances to save time.
- If complexities arise with the promotion state machine, development extends rather than compressing — database and content safety outrank the date.
- **New:** schedule buffer belongs against **Sprint 9**, not the feature sprints. Deferring real AWS to the end means fixture-vs-reality gaps all surface there. See sprint_plan.md, "Consequences of deferring real AWS."
