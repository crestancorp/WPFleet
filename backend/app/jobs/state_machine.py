"""State machine and transition definitions for WPFleet background jobs and promotions."""

from enum import Enum
from typing import Any, Dict, List, Set, Union

try:
    from app.core.exceptions import StateTransitionError
except ImportError:
    from backend.app.core.exceptions import StateTransitionError


class JobType(str, Enum):
    """Supported background job execution types."""

    DISCOVERY = "discovery"
    PROMOTION = "promotion"
    SYNC = "sync"
    BACKUP = "backup"
    RESTORE = "restore"
    SCAN = "scan"
    VALIDATION = "validation"


class PromotionState(str, Enum):
    """17-state machine per PRD §9.8.

    PRD §9.8 is the normative authority for all promotion states.
    The interface must distinguish exactly these 17 states.
    """

    DRAFT = "draft"
    AWAITING_SCAN = "awaiting_scan"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    QUEUED = "queued"
    RUNNING = "running"
    TARGET_READY = "target_ready"
    AWAITING_DNS_SUBMISSION = "awaiting_dns_submission"
    AWAITING_EXTERNAL_DNS = "awaiting_external_dns"
    OBSERVING_DNS = "observing_dns"
    POST_CUTOVER_VALIDATION = "post_cutover_validation"
    FAILED = "failed"
    ROLLBACK_REQUIRED = "rollback_required"
    ROLLING_BACK = "rolling_back"
    ROLLED_BACK = "rolled_back"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class JobStatus(str, Enum):
    """Status states for background jobs."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    ROLLING_BACK = "rolling_back"
    ROLLED_BACK = "rolled_back"


class StepStatus(str, Enum):
    """Status states for individual job steps."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


# Terminal states from which no further forward progress occurs
TERMINAL_STATES: Set[str] = {
    PromotionState.COMPLETED.value,
    PromotionState.ROLLED_BACK.value,
    PromotionState.CANCELLED.value,
}

# Steps skipped during a dry-run promotion execution (skips live mutations)
DRY_RUN_SKIPPED_STEPS: Set[str] = {
    "activating",
    "activated",
    "activate",
    "live_dns_mutation",
    "reload_services",
    "post_activation_check",
    "dns_check",
    "change_dns",
    "post_cutover_validation",
}

# Allowed state transition table for promotion workflow per PRD §9.8
ALLOWED_TRANSITIONS: Dict[str, Set[str]] = {
    # 1. Draft (pre-mutation: exit only to scan/approval or cancelled)
    PromotionState.DRAFT.value: {
        PromotionState.AWAITING_SCAN.value,
        PromotionState.AWAITING_APPROVAL.value,
        PromotionState.CANCELLED.value,
    },
    # 2. Awaiting scan (pre-mutation)
    PromotionState.AWAITING_SCAN.value: {
        PromotionState.AWAITING_APPROVAL.value,
        PromotionState.FAILED.value,
        PromotionState.CANCELLED.value,
    },
    # 3. Awaiting approval (pre-mutation)
    PromotionState.AWAITING_APPROVAL.value: {
        PromotionState.APPROVED.value,
        PromotionState.AWAITING_SCAN.value,
        PromotionState.FAILED.value,
        PromotionState.CANCELLED.value,
    },
    # 4. Approved (pre-mutation)
    PromotionState.APPROVED.value: {
        PromotionState.QUEUED.value,
        PromotionState.RUNNING.value,
        PromotionState.FAILED.value,
        PromotionState.CANCELLED.value,
    },
    # 5. Queued (pre-mutation)
    PromotionState.QUEUED.value: {
        PromotionState.RUNNING.value,
        PromotionState.FAILED.value,
        PromotionState.CANCELLED.value,
    },
    # 6. Running (mutations active)
    PromotionState.RUNNING.value: {
        PromotionState.TARGET_READY.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLBACK_REQUIRED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 7. Target ready
    PromotionState.TARGET_READY.value: {
        PromotionState.AWAITING_DNS_SUBMISSION.value,
        PromotionState.AWAITING_EXTERNAL_DNS.value,
        PromotionState.OBSERVING_DNS.value,
        PromotionState.POST_CUTOVER_VALIDATION.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLBACK_REQUIRED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 8. Awaiting DNS submission
    PromotionState.AWAITING_DNS_SUBMISSION.value: {
        PromotionState.AWAITING_EXTERNAL_DNS.value,
        PromotionState.OBSERVING_DNS.value,
        PromotionState.POST_CUTOVER_VALIDATION.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLBACK_REQUIRED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 9. Awaiting external DNS
    PromotionState.AWAITING_EXTERNAL_DNS.value: {
        PromotionState.OBSERVING_DNS.value,
        PromotionState.POST_CUTOVER_VALIDATION.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLBACK_REQUIRED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 10. Observing DNS
    PromotionState.OBSERVING_DNS.value: {
        PromotionState.POST_CUTOVER_VALIDATION.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLBACK_REQUIRED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 11. Post-cutover validation (sole entry point to completed)
    PromotionState.POST_CUTOVER_VALIDATION.value: {
        PromotionState.COMPLETED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLBACK_REQUIRED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 12. Failed
    PromotionState.FAILED.value: {
        PromotionState.ROLLBACK_REQUIRED.value,
        PromotionState.ROLLING_BACK.value,
    },
    # 13. Rollback required
    PromotionState.ROLLBACK_REQUIRED.value: {
        PromotionState.ROLLING_BACK.value,
        PromotionState.FAILED.value,
        PromotionState.CANCELLED.value,
    },
    # 14. Rolling back (sole entry point to rolled_back)
    PromotionState.ROLLING_BACK.value: {
        PromotionState.ROLLED_BACK.value,
        PromotionState.FAILED.value,
    },
    # 15. Rolled back (Terminal)
    PromotionState.ROLLED_BACK.value: set(),
    # 16. Completed (Terminal)
    PromotionState.COMPLETED.value: set(),
    # 17. Cancelled (Terminal)
    PromotionState.CANCELLED.value: set(),
}

# Allowed state transition table for background jobs (JobStatus)
JOB_ALLOWED_TRANSITIONS: Dict[str, Set[str]] = {
    JobStatus.PENDING.value: {
        JobStatus.RUNNING.value,
        JobStatus.CANCELLED.value,
        JobStatus.FAILED.value,
    },
    JobStatus.RUNNING.value: {
        JobStatus.COMPLETED.value,
        JobStatus.FAILED.value,
        JobStatus.CANCELLED.value,
        JobStatus.ROLLING_BACK.value,
    },
    JobStatus.ROLLING_BACK.value: {
        JobStatus.ROLLED_BACK.value,
        JobStatus.FAILED.value,
    },
    JobStatus.COMPLETED.value: set(),
    JobStatus.FAILED.value: set(),
    JobStatus.CANCELLED.value: set(),
    JobStatus.ROLLED_BACK.value: set(),
}

# Step state transitions
STEP_ALLOWED_TRANSITIONS: Dict[str, Set[str]] = {
    StepStatus.PENDING.value: {
        StepStatus.RUNNING.value,
        StepStatus.COMPLETED.value,
        StepStatus.FAILED.value,
        StepStatus.SKIPPED.value,
        StepStatus.CANCELLED.value,
    },
    StepStatus.RUNNING.value: {
        StepStatus.COMPLETED.value,
        StepStatus.FAILED.value,
        StepStatus.SKIPPED.value,
        StepStatus.CANCELLED.value,
    },
    StepStatus.COMPLETED.value: set(),
    StepStatus.FAILED.value: set(),
    StepStatus.SKIPPED.value: set(),
    StepStatus.CANCELLED.value: set(),
}

# Active states: all defined non-terminal promotion states
ACTIVE_STATES: Set[str] = {
    s for s in ALLOWED_TRANSITIONS.keys() if s not in TERMINAL_STATES
}


def _to_state_str(state: Union[str, PromotionState, JobStatus, StepStatus, Any]) -> str:
    """Normalize a state string or Enum to string representation."""
    if hasattr(state, "value"):
        return str(state.value)
    return str(state)


def validate_transition(
    current_state: Union[str, PromotionState, JobStatus],
    next_state: Union[str, PromotionState, JobStatus],
) -> bool:
    """Validate whether transitioning from current_state to next_state is permitted in promotion state machine.

    Args:
        current_state: Current state of the promotion.
        next_state: Target next state.

    Returns:
        True if the transition is allowed.

    Raises:
        StateTransitionError: If the transition is invalid or unknown.
    """
    curr = _to_state_str(current_state)
    nxt = _to_state_str(next_state)

    if curr not in ALLOWED_TRANSITIONS:
        raise StateTransitionError(f"Unknown current state: '{curr}'")

    allowed = ALLOWED_TRANSITIONS[curr]
    if nxt not in allowed:
        raise StateTransitionError(
            f"Invalid state transition from '{curr}' to '{nxt}'. Allowed transitions: {sorted(list(allowed))}"
        )
    return True


def validate_job_transition(
    current_state: Union[str, JobStatus],
    next_state: Union[str, JobStatus],
) -> bool:
    """Validate whether transitioning a background job from current_state to next_state is permitted.

    Args:
        current_state: Current job status.
        next_state: Target next job status.

    Returns:
        True if the transition is allowed.

    Raises:
        StateTransitionError: If the job transition is invalid or unknown.
    """
    curr = _to_state_str(current_state)
    nxt = _to_state_str(next_state)

    if curr not in JOB_ALLOWED_TRANSITIONS:
        raise StateTransitionError(f"Unknown current state: '{curr}'")

    allowed = JOB_ALLOWED_TRANSITIONS[curr]
    if nxt not in allowed:
        raise StateTransitionError(
            f"Invalid state transition from '{curr}' to '{nxt}'. Allowed transitions: {sorted(list(allowed))}"
        )
    return True


def validate_step_transition(
    current_state: Union[str, StepStatus],
    next_state: Union[str, StepStatus],
) -> bool:
    """Validate whether transitioning a job step from current_state to next_state is permitted.

    Args:
        current_state: Current step status.
        next_state: Target next step status.

    Returns:
        True if the transition is allowed.

    Raises:
        StateTransitionError: If the step transition is invalid or unknown.
    """
    curr = _to_state_str(current_state)
    nxt = _to_state_str(next_state)

    if curr not in STEP_ALLOWED_TRANSITIONS:
        raise StateTransitionError(f"Unknown current step state: '{curr}'")

    allowed = STEP_ALLOWED_TRANSITIONS[curr]
    if nxt not in allowed:
        raise StateTransitionError(
            f"Invalid step state transition from '{curr}' to '{nxt}'. Allowed transitions: {sorted(list(allowed))}"
        )
    return True


def can_transition(
    current_state: Union[str, PromotionState],
    next_state: Union[str, PromotionState],
) -> bool:
    """Check if a promotion transition is valid without raising an exception.

    Args:
        current_state: Current state.
        next_state: Target next state.

    Returns:
        True if transition is allowed, False otherwise.
    """
    try:
        return validate_transition(current_state, next_state)
    except StateTransitionError:
        return False


def can_job_transition(
    current_state: Union[str, JobStatus],
    next_state: Union[str, JobStatus],
) -> bool:
    """Check if a job status transition is valid without raising an exception.

    Args:
        current_state: Current job state.
        next_state: Target next job state.

    Returns:
        True if transition is allowed, False otherwise.
    """
    try:
        return validate_job_transition(current_state, next_state)
    except StateTransitionError:
        return False


def get_allowed_transitions(current_state: Union[str, PromotionState]) -> List[str]:
    """Retrieve all allowed next states from current_state.

    Args:
        current_state: Current state.

    Returns:
        Sorted list of valid next state names.

    Raises:
        StateTransitionError: If current_state is unknown.
    """
    curr = _to_state_str(current_state)
    if curr not in ALLOWED_TRANSITIONS:
        raise StateTransitionError(f"Unknown state: '{curr}'")
    return sorted(list(ALLOWED_TRANSITIONS[curr]))


def get_allowed_job_transitions(current_state: Union[str, JobStatus]) -> List[str]:
    """Retrieve all allowed next states from current_state for background jobs.

    Args:
        current_state: Current job state.

    Returns:
        Sorted list of valid next job state names.

    Raises:
        StateTransitionError: If current_state is unknown.
    """
    curr = _to_state_str(current_state)
    if curr not in JOB_ALLOWED_TRANSITIONS:
        raise StateTransitionError(f"Unknown job state: '{curr}'")
    return sorted(list(JOB_ALLOWED_TRANSITIONS[curr]))


def is_active_state(state: Union[str, PromotionState]) -> bool:
    """Check if a state is currently active (i.e. non-terminal)."""
    curr = _to_state_str(state)
    return curr in ACTIVE_STATES


def is_terminal_state(state: Union[str, PromotionState]) -> bool:
    """Check if a state is terminal."""
    curr = _to_state_str(state)
    return curr in TERMINAL_STATES


def is_dry_run_skippable_step(step_name: str) -> bool:
    """Check if a step should be skipped during dry-run executions."""
    return step_name.lower() in DRY_RUN_SKIPPED_STEPS


def get_promotion_steps(is_dry_run: bool = False) -> List[str]:
    """Get the standard ordered execution step names for promotion.

    These 17 execution steps execute within the RUNNING state per PRD §9.8.

    Args:
        is_dry_run: If True, skips live activation and cutover steps.

    Returns:
        List of step names in execution order.
    """
    standard_steps = [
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

    if is_dry_run:
        return [
            s for s in standard_steps if not is_dry_run_skippable_step(s)
        ]
    return standard_steps
