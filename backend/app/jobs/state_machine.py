"""State machine and transition definitions for WPFleet background jobs and promotions."""

from enum import Enum
from typing import Dict, List, Set, Union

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
    """17-state machine per PRD §9.8 and sprint plan specifications."""

    # 17 forward progression states
    DRAFT = "draft"
    VALIDATING = "validating"
    VALIDATED = "validated"
    BACKING_UP = "backing_up"
    BACKED_UP = "backed_up"
    STAGING = "staging"
    STAGED = "staged"
    SYNCING_DB = "syncing_db"
    DB_SYNCED = "db_synced"
    SYNCING_FILES = "syncing_files"
    FILES_SYNCED = "files_synced"
    TRANSFORMING_CONFIG = "transforming_config"
    CONFIG_TRANSFORMED = "config_transformed"
    VERIFYING = "verifying"
    ACTIVATING = "activating"
    ACTIVATED = "activated"
    COMPLETED = "completed"

    # Terminal / error / rollback / cancellation states
    FAILED = "failed"
    ROLLING_BACK = "rolling_back"
    ROLLED_BACK = "rolled_back"
    CANCELLED = "cancelled"

    # High-level PRD §9.8 lifecycle / UI aliases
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
    ROLLBACK_REQUIRED = "rollback_required"


class JobStatus(str, Enum):
    """Status states for background jobs."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    ROLLING_BACK = "rolling_back"
    ROLLED_BACK = "rolled_back"


class StepStatus(str, Enum):
    """Status states for individual job steps."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    SUCCEEDED = "succeeded"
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

# Allowed state transition table for promotion workflow
ALLOWED_TRANSITIONS: Dict[str, Set[str]] = {
    # 1. Draft
    PromotionState.DRAFT.value: {
        PromotionState.VALIDATING.value,
        PromotionState.AWAITING_SCAN.value,
        PromotionState.AWAITING_APPROVAL.value,
        PromotionState.CANCELLED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
    },
    # 2. Validating
    PromotionState.VALIDATING.value: {
        PromotionState.VALIDATED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 3. Validated
    PromotionState.VALIDATED.value: {
        PromotionState.BACKING_UP.value,
        PromotionState.STAGING.value,
        PromotionState.APPROVED.value,
        PromotionState.QUEUED.value,
        PromotionState.CANCELLED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
    },
    # 4. Backing up
    PromotionState.BACKING_UP.value: {
        PromotionState.BACKED_UP.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 5. Backed up
    PromotionState.BACKED_UP.value: {
        PromotionState.STAGING.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 6. Staging
    PromotionState.STAGING.value: {
        PromotionState.STAGED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 7. Staged
    PromotionState.STAGED.value: {
        PromotionState.SYNCING_DB.value,
        PromotionState.SYNCING_FILES.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 8. Syncing DB
    PromotionState.SYNCING_DB.value: {
        PromotionState.DB_SYNCED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 9. DB Synced
    PromotionState.DB_SYNCED.value: {
        PromotionState.SYNCING_FILES.value,
        PromotionState.TRANSFORMING_CONFIG.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 10. Syncing files
    PromotionState.SYNCING_FILES.value: {
        PromotionState.FILES_SYNCED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 11. Files synced
    PromotionState.FILES_SYNCED.value: {
        PromotionState.TRANSFORMING_CONFIG.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 12. Transforming config
    PromotionState.TRANSFORMING_CONFIG.value: {
        PromotionState.CONFIG_TRANSFORMED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 13. Config transformed
    PromotionState.CONFIG_TRANSFORMED.value: {
        PromotionState.VERIFYING.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 14. Verifying (supports dry-run skip directly to COMPLETED)
    PromotionState.VERIFYING.value: {
        PromotionState.ACTIVATING.value,
        PromotionState.COMPLETED.value,  # Dry-run skip
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 15. Activating
    PromotionState.ACTIVATING.value: {
        PromotionState.ACTIVATED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 16. Activated
    PromotionState.ACTIVATED.value: {
        PromotionState.COMPLETED.value,
        PromotionState.POST_CUTOVER_VALIDATION.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    # 17. Completed (Terminal)
    PromotionState.COMPLETED.value: set(),
    # Rollback states
    PromotionState.ROLLING_BACK.value: {
        PromotionState.ROLLED_BACK.value,
        PromotionState.FAILED.value,
    },
    # Rolled back (Terminal)
    PromotionState.ROLLED_BACK.value: set(),
    # Failed
    PromotionState.FAILED.value: {
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.ROLLBACK_REQUIRED.value,
    },
    # Cancelled (Terminal)
    PromotionState.CANCELLED.value: set(),
    # Extended PRD §9.8 states
    PromotionState.AWAITING_SCAN.value: {
        PromotionState.AWAITING_APPROVAL.value,
        PromotionState.VALIDATING.value,
        PromotionState.FAILED.value,
        PromotionState.CANCELLED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
    },
    PromotionState.AWAITING_APPROVAL.value: {
        PromotionState.APPROVED.value,
        PromotionState.CANCELLED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
    },
    PromotionState.APPROVED.value: {
        PromotionState.QUEUED.value,
        PromotionState.RUNNING.value,
        PromotionState.VALIDATING.value,
        PromotionState.CANCELLED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
    },
    PromotionState.QUEUED.value: {
        PromotionState.RUNNING.value,
        PromotionState.VALIDATING.value,
        PromotionState.BACKING_UP.value,
        PromotionState.CANCELLED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
    },
    PromotionState.RUNNING.value: {
        PromotionState.TARGET_READY.value,
        PromotionState.VALIDATING.value,
        PromotionState.BACKING_UP.value,
        PromotionState.COMPLETED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    PromotionState.TARGET_READY.value: {
        PromotionState.AWAITING_DNS_SUBMISSION.value,
        PromotionState.ACTIVATING.value,
        PromotionState.COMPLETED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    PromotionState.AWAITING_DNS_SUBMISSION.value: {
        PromotionState.AWAITING_EXTERNAL_DNS.value,
        PromotionState.OBSERVING_DNS.value,
        PromotionState.POST_CUTOVER_VALIDATION.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    PromotionState.AWAITING_EXTERNAL_DNS.value: {
        PromotionState.OBSERVING_DNS.value,
        PromotionState.POST_CUTOVER_VALIDATION.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    PromotionState.OBSERVING_DNS.value: {
        PromotionState.POST_CUTOVER_VALIDATION.value,
        PromotionState.COMPLETED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    PromotionState.POST_CUTOVER_VALIDATION.value: {
        PromotionState.COMPLETED.value,
        PromotionState.FAILED.value,
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.CANCELLED.value,
    },
    PromotionState.ROLLBACK_REQUIRED.value: {
        PromotionState.ROLLING_BACK.value,
        PromotionState.ROLLED_BACK.value,
        PromotionState.FAILED.value,
    },
}

# Active states: all defined non-terminal states
ACTIVE_STATES: Set[str] = {
    s for s in ALLOWED_TRANSITIONS.keys() if s not in TERMINAL_STATES
}


def _to_state_str(state: Union[str, PromotionState]) -> str:
    """Normalize a state string or PromotionState enum to string representation."""
    if isinstance(state, PromotionState):
        return state.value
    return str(state)


def validate_transition(
    current_state: Union[str, PromotionState],
    next_state: Union[str, PromotionState],
) -> bool:
    """Validate whether transitioning from current_state to next_state is permitted.

    Args:
        current_state: Current state of the promotion / job.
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


def can_transition(
    current_state: Union[str, PromotionState],
    next_state: Union[str, PromotionState],
) -> bool:
    """Check if a transition is valid without raising an exception.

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
