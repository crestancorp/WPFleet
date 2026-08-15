"""WPFleet background jobs, state machine, and execution engine package."""

try:
    from app.jobs.engine import (
        advance_step,
        cancel_job,
        create_job,
        fail_job,
        get_job,
        get_stale_jobs,
        list_jobs,
        start_job,
        transition,
        update_heartbeat,
    )
    from app.jobs.runner import (
        JobRunner,
        recover_stale_jobs_on_startup,
    )
    from app.jobs.state_machine import (
        ACTIVE_STATES,
        ALLOWED_TRANSITIONS,
        DRY_RUN_SKIPPED_STEPS,
        JOB_ALLOWED_TRANSITIONS,
        STEP_ALLOWED_TRANSITIONS,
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
except ImportError:
    from backend.app.jobs.engine import (
        advance_step,
        cancel_job,
        create_job,
        fail_job,
        get_job,
        get_stale_jobs,
        list_jobs,
        start_job,
        transition,
        update_heartbeat,
    )
    from backend.app.jobs.runner import (
        JobRunner,
        recover_stale_jobs_on_startup,
    )
    from backend.app.jobs.state_machine import (
        ACTIVE_STATES,
        ALLOWED_TRANSITIONS,
        DRY_RUN_SKIPPED_STEPS,
        JOB_ALLOWED_TRANSITIONS,
        STEP_ALLOWED_TRANSITIONS,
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

__all__ = [
    # Enums
    "JobType",
    "PromotionState",
    "JobStatus",
    "StepStatus",
    # Constants
    "ALLOWED_TRANSITIONS",
    "JOB_ALLOWED_TRANSITIONS",
    "STEP_ALLOWED_TRANSITIONS",
    "ACTIVE_STATES",
    "TERMINAL_STATES",
    "DRY_RUN_SKIPPED_STEPS",
    # State machine functions
    "validate_transition",
    "validate_job_transition",
    "validate_step_transition",
    "can_transition",
    "can_job_transition",
    "get_allowed_transitions",
    "get_allowed_job_transitions",
    "is_active_state",
    "is_terminal_state",
    "is_dry_run_skippable_step",
    "get_promotion_steps",
    # Engine functions
    "create_job",
    "start_job",
    "advance_step",
    "fail_job",
    "cancel_job",
    "transition",
    "get_stale_jobs",
    "update_heartbeat",
    "get_job",
    "list_jobs",
    # Runner
    "JobRunner",
    "recover_stale_jobs_on_startup",
]

