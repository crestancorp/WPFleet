"""Unit tests for WPFleet promotion state machine and transition logic."""

import pytest

from app.core.exceptions import StateTransitionError
from app.jobs.state_machine import (
    ACTIVE_STATES,
    ALLOWED_TRANSITIONS,
    DRY_RUN_SKIPPED_STEPS,
    JOB_ALLOWED_TRANSITIONS,
    TERMINAL_STATES,
    JobStatus,
    JobType,
    PromotionState,
    StepStatus,
    can_job_transition,
    can_transition,
    get_allowed_job_transitions,
    get_allowed_transitions,
    get_promotion_steps,
    is_active_state,
    is_dry_run_skippable_step,
    is_terminal_state,
    validate_job_transition,
    validate_step_transition,
    validate_transition,
)


def test_job_type_enum_members():
    """Verify JobType enum defines all required background job execution types."""
    assert JobType.DISCOVERY.value == "discovery"
    assert JobType.PROMOTION.value == "promotion"
    assert JobType.SYNC.value == "sync"
    assert JobType.BACKUP.value == "backup"
    assert JobType.RESTORE.value == "restore"
    assert JobType.SCAN.value == "scan"
    assert JobType.VALIDATION.value == "validation"


def test_promotion_state_exact_prd_9_8_17_states():
    """Verify PromotionState enum includes exactly the 17 PRD §9.8 canonical states."""
    # Literal list copied verbatim from PRD §9.8 normative specification
    prd_9_8_canonical_states = [
        "draft",
        "awaiting_scan",
        "awaiting_approval",
        "approved",
        "queued",
        "running",
        "target_ready",
        "awaiting_dns_submission",
        "awaiting_external_dns",
        "observing_dns",
        "post_cutover_validation",
        "failed",
        "rollback_required",
        "rolling_back",
        "rolled_back",
        "completed",
        "cancelled",
    ]

    # Exactly 17 states required
    assert len(prd_9_8_canonical_states) == 17
    assert len(PromotionState) == 17

    # Ensure member values match the canonical list in order
    assert [s.value for s in PromotionState] == prd_9_8_canonical_states
    assert set(s.value for s in PromotionState) == set(prd_9_8_canonical_states)

    # Verify instantiation by string value
    for state_val in prd_9_8_canonical_states:
        enum_member = PromotionState(state_val)
        assert enum_member.value == state_val

    # Explicitly assert execution phases are NOT in PromotionState enum
    execution_phases = [
        "validating",
        "validated",
        "backing_up",
        "backed_up",
        "staging",
        "staged",
        "syncing_db",
        "db_synced",
        "syncing_files",
        "files_synced",
        "transforming_config",
        "config_transformed",
        "verifying",
        "activating",
        "activated",
    ]
    for phase in execution_phases:
        assert phase not in [s.value for s in PromotionState]
        assert not hasattr(PromotionState, phase.upper())


def test_every_prd_state_reachable_from_draft():
    """Verify that every state defined in PRD §9.8 is reachable from 'draft' via ALLOWED_TRANSITIONS."""
    visited = set()
    queue = [PromotionState.DRAFT.value]

    while queue:
        curr = queue.pop(0)
        if curr in visited:
            continue
        visited.add(curr)
        for nxt in ALLOWED_TRANSITIONS.get(curr, set()):
            if nxt not in visited and nxt in [s.value for s in PromotionState]:
                queue.append(nxt)

    # Every one of the 17 PRD states must be reachable from draft
    for state in PromotionState:
        assert state.value in visited, f"State '{state.value}' is not reachable from 'draft'"

    assert len(visited) == 17


def test_get_promotion_steps_returns_17_execution_steps():
    """Verify get_promotion_steps() returns the 17 execution steps executing inside 'running'."""
    expected_execution_steps = [
        "lock_source",
        "verify_scan",
        "validate_target",
        "backup_target_files",
        "backup_target_db",
        "package_source",
        "export_source_db",
        "stage_files",
        "import_database",
        "transform_config",
        "configure_runtime",
        "validate_staged",
        "activate",
        "reload_services",
        "post_activation_check",
        "dns_check",
        "post_cutover_validation",
    ]
    steps = get_promotion_steps(is_dry_run=False)
    assert len(steps) == 17
    assert steps == expected_execution_steps


def test_promotion_state_terminal_and_error_states():
    """Verify PromotionState enum includes failed, rollback, and cancellation states."""
    assert PromotionState.FAILED.value == "failed"
    assert PromotionState.ROLLBACK_REQUIRED.value == "rollback_required"
    assert PromotionState.ROLLING_BACK.value == "rolling_back"
    assert PromotionState.ROLLED_BACK.value == "rolled_back"
    assert PromotionState.CANCELLED.value == "cancelled"


def test_job_and_step_status_enums():
    """Verify JobStatus and StepStatus enums have expected values and no SUCCEEDED member."""
    assert JobStatus.PENDING.value == "pending"
    assert JobStatus.RUNNING.value == "running"
    assert JobStatus.COMPLETED.value == "completed"
    assert JobStatus.FAILED.value == "failed"
    assert JobStatus.CANCELLED.value == "cancelled"
    assert JobStatus.ROLLING_BACK.value == "rolling_back"
    assert JobStatus.ROLLED_BACK.value == "rolled_back"

    assert StepStatus.PENDING.value == "pending"
    assert StepStatus.RUNNING.value == "running"
    assert StepStatus.COMPLETED.value == "completed"
    assert StepStatus.FAILED.value == "failed"
    assert StepStatus.SKIPPED.value == "skipped"
    assert StepStatus.CANCELLED.value == "cancelled"

    # Verify no enum member named SUCCEEDED exists in JobStatus or StepStatus
    assert not hasattr(JobStatus, "SUCCEEDED"), "JobStatus must not contain SUCCEEDED"
    assert "SUCCEEDED" not in JobStatus.__members__, "JobStatus members must not contain SUCCEEDED"
    assert "succeeded" not in [s.value for s in JobStatus], "JobStatus values must not contain 'succeeded'"

    assert not hasattr(StepStatus, "SUCCEEDED"), "StepStatus must not contain SUCCEEDED"
    assert "SUCCEEDED" not in StepStatus.__members__, "StepStatus members must not contain SUCCEEDED"
    assert "succeeded" not in [s.value for s in StepStatus], "StepStatus values must not contain 'succeeded'"


def test_full_happy_path_succeeds():
    """Verify sequential forward progression across the entire PRD lifecycle passes validation."""
    forward_path = [
        PromotionState.DRAFT,
        PromotionState.AWAITING_SCAN,
        PromotionState.AWAITING_APPROVAL,
        PromotionState.APPROVED,
        PromotionState.QUEUED,
        PromotionState.RUNNING,
        PromotionState.TARGET_READY,
        PromotionState.AWAITING_DNS_SUBMISSION,
        PromotionState.AWAITING_EXTERNAL_DNS,
        PromotionState.OBSERVING_DNS,
        PromotionState.POST_CUTOVER_VALIDATION,
        PromotionState.COMPLETED,
    ]

    for i in range(len(forward_path) - 1):
        curr = forward_path[i]
        nxt = forward_path[i + 1]
        assert validate_transition(curr, nxt) is True
        assert validate_transition(curr.value, nxt.value) is True
        assert can_transition(curr, nxt) is True


def test_disallow_rollback_from_pre_mutation_states():
    """Verify pre-mutation states cannot transition to rollback_required, rolling_back, or rolled_back."""
    pre_mutation_states = [
        PromotionState.DRAFT,
        PromotionState.AWAITING_SCAN,
        PromotionState.AWAITING_APPROVAL,
        PromotionState.APPROVED,
        PromotionState.QUEUED,
    ]

    forbidden_rollback_targets = [
        PromotionState.ROLLBACK_REQUIRED,
        PromotionState.ROLLING_BACK,
        PromotionState.ROLLED_BACK,
    ]

    for state in pre_mutation_states:
        for target in forbidden_rollback_targets:
            with pytest.raises(StateTransitionError):
                validate_transition(state, target)
            assert can_transition(state, target) is False
            assert can_transition(state.value, target.value) is False


def test_valid_rollback_and_failure_paths():
    """Verify valid failure and rollback transition paths succeed."""
    # Mutating states where rollback entry is permitted
    mutating_states = [
        PromotionState.RUNNING,
        PromotionState.TARGET_READY,
        PromotionState.AWAITING_DNS_SUBMISSION,
        PromotionState.AWAITING_EXTERNAL_DNS,
        PromotionState.OBSERVING_DNS,
        PromotionState.POST_CUTOVER_VALIDATION,
    ]

    for state in mutating_states:
        # Can transition to rollback_required
        assert validate_transition(state, PromotionState.ROLLBACK_REQUIRED) is True
        assert can_transition(state, "rollback_required") is True

        # Can transition directly to rolling_back
        assert validate_transition(state, PromotionState.ROLLING_BACK) is True
        assert can_transition(state, "rolling_back") is True

    # Failed state can enter rollback
    assert validate_transition(PromotionState.FAILED, PromotionState.ROLLBACK_REQUIRED) is True
    assert validate_transition(PromotionState.FAILED, PromotionState.ROLLING_BACK) is True

    # Rollback required can progress to rolling_back
    assert validate_transition(PromotionState.ROLLBACK_REQUIRED, PromotionState.ROLLING_BACK) is True
    assert can_transition(PromotionState.ROLLBACK_REQUIRED, PromotionState.ROLLING_BACK) is True

    # Rolling back completes into rolled_back
    assert validate_transition(PromotionState.ROLLING_BACK, PromotionState.ROLLED_BACK) is True
    assert can_transition(PromotionState.ROLLING_BACK, PromotionState.ROLLED_BACK) is True

    # Rolling back can also fail
    assert validate_transition(PromotionState.ROLLING_BACK, PromotionState.FAILED) is True
    assert can_transition(PromotionState.ROLLING_BACK, PromotionState.FAILED) is True


def test_rolling_back_is_only_path_to_rolled_back():
    """Verify rolled_back is unreachable except from rolling_back."""
    for state in PromotionState:
        if state == PromotionState.ROLLING_BACK:
            assert validate_transition(state, PromotionState.ROLLED_BACK) is True
            assert can_transition(state, PromotionState.ROLLED_BACK) is True
        else:
            with pytest.raises(StateTransitionError):
                validate_transition(state, PromotionState.ROLLED_BACK)
            assert can_transition(state, PromotionState.ROLLED_BACK) is False


def test_illegal_shortcuts_raise_state_transition_error():
    """Verify illegal shortcut transitions raise StateTransitionError."""
    # running -> completed (must go through post_cutover_validation)
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.RUNNING, PromotionState.COMPLETED)
    assert can_transition(PromotionState.RUNNING, PromotionState.COMPLETED) is False
    assert can_transition("running", "completed") is False

    # draft -> rolled_back
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.DRAFT, PromotionState.ROLLED_BACK)
    assert can_transition(PromotionState.DRAFT, PromotionState.ROLLED_BACK) is False
    assert can_transition("draft", "rolled_back") is False

    # approved -> rolling_back
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.APPROVED, PromotionState.ROLLING_BACK)
    assert can_transition(PromotionState.APPROVED, PromotionState.ROLLING_BACK) is False

    # target_ready -> completed
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.TARGET_READY, PromotionState.COMPLETED)
    assert can_transition(PromotionState.TARGET_READY, PromotionState.COMPLETED) is False

    # observing_dns -> completed
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.OBSERVING_DNS, PromotionState.COMPLETED)
    assert can_transition(PromotionState.OBSERVING_DNS, PromotionState.COMPLETED) is False

    # draft -> failed (draft exit limited to cancelled only)
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.DRAFT, PromotionState.FAILED)
    assert can_transition(PromotionState.DRAFT, PromotionState.FAILED) is False

    # draft -> completed
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.DRAFT, PromotionState.COMPLETED)
    assert can_transition(PromotionState.DRAFT, PromotionState.COMPLETED) is False

    # queued -> rolling_back
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.QUEUED, PromotionState.ROLLING_BACK)
    assert can_transition(PromotionState.QUEUED, PromotionState.ROLLING_BACK) is False

    # awaiting_scan -> rollback_required
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.AWAITING_SCAN, PromotionState.ROLLBACK_REQUIRED)
    assert can_transition(PromotionState.AWAITING_SCAN, PromotionState.ROLLBACK_REQUIRED) is False

    # awaiting_approval -> rolling_back
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.AWAITING_APPROVAL, PromotionState.ROLLING_BACK)
    assert can_transition(PromotionState.AWAITING_APPROVAL, PromotionState.ROLLING_BACK) is False


def test_failure_transitions_from_allowed_states():
    """Verify states allowed to transition to failed succeed, and draft cannot fail directly."""
    states_allowed_to_fail = [
        PromotionState.AWAITING_SCAN,
        PromotionState.AWAITING_APPROVAL,
        PromotionState.APPROVED,
        PromotionState.QUEUED,
        PromotionState.RUNNING,
        PromotionState.TARGET_READY,
        PromotionState.AWAITING_DNS_SUBMISSION,
        PromotionState.AWAITING_EXTERNAL_DNS,
        PromotionState.OBSERVING_DNS,
        PromotionState.POST_CUTOVER_VALIDATION,
        PromotionState.ROLLBACK_REQUIRED,
        PromotionState.ROLLING_BACK,
    ]
    for st in states_allowed_to_fail:
        assert validate_transition(st, PromotionState.FAILED) is True
        assert can_transition(st, "failed") is True

    # Draft cannot transition directly to failed
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.DRAFT, PromotionState.FAILED)
    assert can_transition(PromotionState.DRAFT, PromotionState.FAILED) is False


def test_cancellation_transitions_from_non_terminal_states():
    """Verify cancellable states can transition to cancelled."""
    cancellable_states = [
        PromotionState.DRAFT,
        PromotionState.AWAITING_SCAN,
        PromotionState.AWAITING_APPROVAL,
        PromotionState.APPROVED,
        PromotionState.QUEUED,
        PromotionState.RUNNING,
        PromotionState.TARGET_READY,
        PromotionState.AWAITING_DNS_SUBMISSION,
        PromotionState.AWAITING_EXTERNAL_DNS,
        PromotionState.OBSERVING_DNS,
        PromotionState.POST_CUTOVER_VALIDATION,
        PromotionState.ROLLBACK_REQUIRED,
    ]
    for st in cancellable_states:
        assert validate_transition(st, PromotionState.CANCELLED) is True
        assert can_transition(st, "cancelled") is True

    # Rolling back cannot be cancelled (active rollback must finish or fail)
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.ROLLING_BACK, PromotionState.CANCELLED)
    assert can_transition(PromotionState.ROLLING_BACK, PromotionState.CANCELLED) is False


def test_invalid_transitions_raise_state_transition_error():
    """Verify invalid transitions raise StateTransitionError."""
    # Cannot jump backwards from post_cutover_validation to draft
    with pytest.raises(StateTransitionError) as exc_info:
        validate_transition(PromotionState.POST_CUTOVER_VALIDATION, PromotionState.DRAFT)
    assert "Invalid state transition" in str(exc_info.value)
    assert can_transition(PromotionState.POST_CUTOVER_VALIDATION, PromotionState.DRAFT) is False

    # Cannot transition out of completed (terminal state)
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.COMPLETED, PromotionState.RUNNING)
    assert can_transition(PromotionState.COMPLETED, PromotionState.RUNNING) is False

    # Cannot transition out of rolled_back (terminal state)
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.ROLLED_BACK, PromotionState.DRAFT)
    assert can_transition(PromotionState.ROLLED_BACK, PromotionState.DRAFT) is False

    # Cannot transition out of cancelled (terminal state)
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.CANCELLED, PromotionState.RUNNING)
    assert can_transition(PromotionState.CANCELLED, PromotionState.RUNNING) is False


def test_unknown_state_raises_state_transition_error():
    """Verify passing unknown state names raises StateTransitionError."""
    with pytest.raises(StateTransitionError) as exc_info:
        validate_transition("non_existent_state", "draft")
    assert "Unknown current state" in str(exc_info.value)

    with pytest.raises(StateTransitionError) as exc_info:
        get_allowed_transitions("invalid_state_xyz")
    assert "Unknown state" in str(exc_info.value)


def test_get_allowed_transitions():
    """Verify get_allowed_transitions returns sorted list of valid next states."""
    draft_transitions = get_allowed_transitions(PromotionState.DRAFT)
    assert isinstance(draft_transitions, list)
    assert draft_transitions == sorted(draft_transitions)
    assert draft_transitions == ["awaiting_approval", "awaiting_scan", "cancelled"]

    completed_transitions = get_allowed_transitions(PromotionState.COMPLETED)
    assert completed_transitions == []

    rolled_back_transitions = get_allowed_transitions(PromotionState.ROLLED_BACK)
    assert rolled_back_transitions == []

    cancelled_transitions = get_allowed_transitions(PromotionState.CANCELLED)
    assert cancelled_transitions == []


def test_dry_run_skippable_steps_and_filtering():
    """Verify dry-run execution steps skip live activation and DNS mutations."""
    # Check skippable steps classification
    assert is_dry_run_skippable_step("activating") is True
    assert is_dry_run_skippable_step("activated") is True
    assert is_dry_run_skippable_step("live_dns_mutation") is True
    assert is_dry_run_skippable_step("reload_services") is True
    assert is_dry_run_skippable_step("post_activation_check") is True
    assert is_dry_run_skippable_step("dns_check") is True
    assert is_dry_run_skippable_step("stage_files") is False
    assert is_dry_run_skippable_step("backup_target_files") is False

    # Check get_promotion_steps filtering
    standard_steps = get_promotion_steps(is_dry_run=False)
    dry_run_steps = get_promotion_steps(is_dry_run=True)

    assert "activate" in standard_steps
    assert "reload_services" in standard_steps
    assert "dns_check" in standard_steps

    assert "activate" not in dry_run_steps
    assert "reload_services" not in dry_run_steps
    assert "dns_check" not in dry_run_steps
    assert "validate_staged" in dry_run_steps
    assert len(dry_run_steps) < len(standard_steps)


def test_is_active_and_terminal_states():
    """Verify is_active_state and is_terminal_state helpers."""
    assert is_active_state(PromotionState.DRAFT) is True
    assert is_active_state(PromotionState.RUNNING) is True
    assert is_active_state(PromotionState.TARGET_READY) is True

    assert is_terminal_state(PromotionState.COMPLETED) is True
    assert is_terminal_state(PromotionState.ROLLED_BACK) is True
    assert is_terminal_state(PromotionState.CANCELLED) is True

    assert is_active_state(PromotionState.COMPLETED) is False
    assert is_terminal_state(PromotionState.DRAFT) is False
    assert is_terminal_state(PromotionState.RUNNING) is False


def test_step_transitions_enforcement():
    """Verify step transition validation logic."""
    assert validate_step_transition(StepStatus.PENDING, StepStatus.RUNNING) is True
    assert validate_step_transition(StepStatus.RUNNING, StepStatus.COMPLETED) is True
    assert validate_step_transition(StepStatus.RUNNING, StepStatus.FAILED) is True
    assert validate_step_transition(StepStatus.PENDING, StepStatus.CANCELLED) is True
    assert validate_step_transition(StepStatus.PENDING, StepStatus.SKIPPED) is True

    with pytest.raises(StateTransitionError):
        validate_step_transition(StepStatus.COMPLETED, StepStatus.RUNNING)

    with pytest.raises(StateTransitionError):
        validate_step_transition(StepStatus.FAILED, StepStatus.RUNNING)

    with pytest.raises(StateTransitionError):
        validate_step_transition(StepStatus.SKIPPED, StepStatus.RUNNING)

    with pytest.raises(StateTransitionError):
        validate_step_transition(StepStatus.CANCELLED, StepStatus.RUNNING)


def test_job_status_transitions():
    """Verify background job status transitions via JOB_ALLOWED_TRANSITIONS."""
    # Pending transitions
    assert validate_job_transition(JobStatus.PENDING, JobStatus.RUNNING) is True
    assert validate_job_transition(JobStatus.PENDING, JobStatus.CANCELLED) is True
    assert validate_job_transition(JobStatus.PENDING, JobStatus.FAILED) is True
    assert can_job_transition(JobStatus.PENDING, JobStatus.RUNNING) is True

    # Running transitions
    assert validate_job_transition(JobStatus.RUNNING, JobStatus.COMPLETED) is True
    assert validate_job_transition(JobStatus.RUNNING, JobStatus.FAILED) is True
    assert validate_job_transition(JobStatus.RUNNING, JobStatus.CANCELLED) is True
    assert validate_job_transition(JobStatus.RUNNING, JobStatus.ROLLING_BACK) is True

    # Rolling back transitions
    assert validate_job_transition(JobStatus.ROLLING_BACK, JobStatus.ROLLED_BACK) is True
    assert validate_job_transition(JobStatus.ROLLING_BACK, JobStatus.FAILED) is True

    # Terminal states
    assert get_allowed_job_transitions(JobStatus.COMPLETED) == []
    assert get_allowed_job_transitions(JobStatus.FAILED) == []
    assert get_allowed_job_transitions(JobStatus.CANCELLED) == []
    assert get_allowed_job_transitions(JobStatus.ROLLED_BACK) == []

    # Invalid transitions
    with pytest.raises(StateTransitionError):
        validate_job_transition(JobStatus.PENDING, JobStatus.COMPLETED)

    with pytest.raises(StateTransitionError):
        validate_job_transition(JobStatus.COMPLETED, JobStatus.RUNNING)

    with pytest.raises(StateTransitionError):
        validate_job_transition("invalid_job_state", JobStatus.RUNNING)

