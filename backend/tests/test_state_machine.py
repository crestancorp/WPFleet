"""Unit tests for WPFleet promotion state machine and transition logic."""

import pytest

from app.core.exceptions import StateTransitionError
from app.jobs.state_machine import (
    ACTIVE_STATES,
    ALLOWED_TRANSITIONS,
    DRY_RUN_SKIPPED_STEPS,
    TERMINAL_STATES,
    JobStatus,
    JobType,
    PromotionState,
    StepStatus,
    can_transition,
    get_allowed_transitions,
    get_promotion_steps,
    is_active_state,
    is_dry_run_skippable_step,
    is_terminal_state,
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


def test_promotion_state_17_forward_states():
    """Verify PromotionState enum includes the 17 forward progression states."""
    expected_forward_states = [
        "draft",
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
        "completed",
    ]
    for state_val in expected_forward_states:
        enum_member = PromotionState(state_val)
        assert enum_member.value == state_val


def test_promotion_state_terminal_and_error_states():
    """Verify PromotionState enum includes failed, rolling_back, rolled_back, and cancelled states."""
    assert PromotionState.FAILED.value == "failed"
    assert PromotionState.ROLLING_BACK.value == "rolling_back"
    assert PromotionState.ROLLED_BACK.value == "rolled_back"
    assert PromotionState.CANCELLED.value == "cancelled"


def test_job_and_step_status_enums():
    """Verify JobStatus and StepStatus enums have expected values."""
    assert JobStatus.PENDING.value == "pending"
    assert JobStatus.RUNNING.value == "running"
    assert JobStatus.COMPLETED.value == "completed"
    assert JobStatus.SUCCEEDED.value == "succeeded"
    assert JobStatus.FAILED.value == "failed"
    assert JobStatus.CANCELLED.value == "cancelled"

    assert StepStatus.PENDING.value == "pending"
    assert StepStatus.RUNNING.value == "running"
    assert StepStatus.COMPLETED.value == "completed"
    assert StepStatus.FAILED.value == "failed"
    assert StepStatus.SKIPPED.value == "skipped"
    assert StepStatus.CANCELLED.value == "cancelled"


def test_every_forward_transition_in_17_state_machine():
    """Verify sequential forward progression across all 17 states passes validation."""
    forward_path = [
        PromotionState.DRAFT,
        PromotionState.VALIDATING,
        PromotionState.VALIDATED,
        PromotionState.BACKING_UP,
        PromotionState.BACKED_UP,
        PromotionState.STAGING,
        PromotionState.STAGED,
        PromotionState.SYNCING_DB,
        PromotionState.DB_SYNCED,
        PromotionState.SYNCING_FILES,
        PromotionState.FILES_SYNCED,
        PromotionState.TRANSFORMING_CONFIG,
        PromotionState.CONFIG_TRANSFORMED,
        PromotionState.VERIFYING,
        PromotionState.ACTIVATING,
        PromotionState.ACTIVATED,
        PromotionState.COMPLETED,
    ]

    for i in range(len(forward_path) - 1):
        curr = forward_path[i]
        nxt = forward_path[i + 1]
        assert validate_transition(curr, nxt) is True
        assert validate_transition(curr.value, nxt.value) is True
        assert can_transition(curr, nxt) is True


def test_rollback_transitions_from_all_active_states():
    """Verify that any active state can transition to rolling_back and rolled_back."""
    for state_name in ACTIVE_STATES:
        # From any active state other than rolling_back, allow transition to rolling_back
        if state_name != PromotionState.ROLLING_BACK.value:
            assert validate_transition(state_name, PromotionState.ROLLING_BACK) is True
            assert can_transition(state_name, "rolling_back") is True

        # From rolling_back (and all other active states), allow transition to rolled_back
        assert validate_transition(state_name, PromotionState.ROLLED_BACK) is True
        assert can_transition(state_name, "rolled_back") is True


def test_failure_transitions_from_active_states():
    """Verify active states can transition to failed."""
    active_forward_states = [
        "draft",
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
    for st in active_forward_states:
        assert validate_transition(st, PromotionState.FAILED) is True
        assert can_transition(st, "failed") is True


def test_cancellation_transitions_from_non_terminal_states():
    """Verify cancellable states can transition to cancelled."""
    cancellable_states = [
        "draft",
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
    for st in cancellable_states:
        assert validate_transition(st, PromotionState.CANCELLED) is True
        assert can_transition(st, "cancelled") is True


def test_invalid_transitions_raise_state_transition_error():
    """Verify invalid transitions raise StateTransitionError."""
    # Cannot jump backwards from activated to draft
    with pytest.raises(StateTransitionError) as exc_info:
        validate_transition(PromotionState.ACTIVATED, PromotionState.DRAFT)
    assert "Invalid state transition" in str(exc_info.value)
    assert can_transition(PromotionState.ACTIVATED, PromotionState.DRAFT) is False

    # Cannot jump from draft directly to activated
    with pytest.raises(StateTransitionError) as exc_info:
        validate_transition(PromotionState.DRAFT, PromotionState.ACTIVATED)
    assert "Invalid state transition" in str(exc_info.value)
    assert can_transition(PromotionState.DRAFT, PromotionState.ACTIVATED) is False

    # Cannot transition out of completed (terminal state)
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.COMPLETED, PromotionState.VALIDATING)
    assert can_transition(PromotionState.COMPLETED, PromotionState.VALIDATING) is False

    # Cannot transition out of rolled_back (terminal state)
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.ROLLED_BACK, PromotionState.DRAFT)
    assert can_transition(PromotionState.ROLLED_BACK, PromotionState.DRAFT) is False

    # Cannot transition out of cancelled (terminal state)
    with pytest.raises(StateTransitionError):
        validate_transition(PromotionState.CANCELLED, PromotionState.VALIDATING)
    assert can_transition(PromotionState.CANCELLED, PromotionState.VALIDATING) is False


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
    assert "validating" in draft_transitions
    assert "cancelled" in draft_transitions
    assert "failed" in draft_transitions

    completed_transitions = get_allowed_transitions(PromotionState.COMPLETED)
    assert completed_transitions == []

    rolled_back_transitions = get_allowed_transitions(PromotionState.ROLLED_BACK)
    assert rolled_back_transitions == []


def test_dry_run_flow_and_step_skipping():
    """Verify dry-run execution steps skip live activation and DNS mutations."""
    # Verifying can transition directly to completed in dry-run mode
    assert validate_transition(PromotionState.VERIFYING, PromotionState.COMPLETED) is True
    assert can_transition("verifying", "completed") is True

    # Check skippable steps classification
    assert is_dry_run_skippable_step("activating") is True
    assert is_dry_run_skippable_step("activated") is True
    assert is_dry_run_skippable_step("live_dns_mutation") is True
    assert is_dry_run_skippable_step("reload_services") is True
    assert is_dry_run_skippable_step("post_activation_check") is True
    assert is_dry_run_skippable_step("dns_check") is True
    assert is_dry_run_skippable_step("staging") is False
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
    assert is_active_state(PromotionState.SYNCING_DB) is True
    assert is_active_state(PromotionState.VERIFYING) is True

    assert is_terminal_state(PromotionState.COMPLETED) is True
    assert is_terminal_state(PromotionState.ROLLED_BACK) is True
    assert is_terminal_state(PromotionState.CANCELLED) is True

    assert is_active_state(PromotionState.COMPLETED) is False
    assert is_terminal_state(PromotionState.DRAFT) is False
    assert is_terminal_state(PromotionState.STAGING) is False


def test_extended_prd_states():
    """Verify extended PRD §9.8 states transition properly."""
    assert validate_transition(PromotionState.AWAITING_SCAN, PromotionState.AWAITING_APPROVAL) is True
    assert validate_transition(PromotionState.AWAITING_APPROVAL, PromotionState.APPROVED) is True
    assert validate_transition(PromotionState.APPROVED, PromotionState.QUEUED) is True
    assert validate_transition(PromotionState.QUEUED, PromotionState.RUNNING) is True
    assert validate_transition(PromotionState.RUNNING, PromotionState.TARGET_READY) is True
    assert validate_transition(PromotionState.TARGET_READY, PromotionState.AWAITING_DNS_SUBMISSION) is True
    assert validate_transition(PromotionState.AWAITING_DNS_SUBMISSION, PromotionState.AWAITING_EXTERNAL_DNS) is True
    assert validate_transition(PromotionState.AWAITING_EXTERNAL_DNS, PromotionState.OBSERVING_DNS) is True
    assert validate_transition(PromotionState.OBSERVING_DNS, PromotionState.POST_CUTOVER_VALIDATION) is True
    assert validate_transition(PromotionState.POST_CUTOVER_VALIDATION, PromotionState.COMPLETED) is True
    assert validate_transition(PromotionState.ROLLBACK_REQUIRED, PromotionState.ROLLING_BACK) is True
    assert validate_transition(PromotionState.ROLLING_BACK, PromotionState.ROLLED_BACK) is True
