"""WPFleet SQLAlchemy models package.

Exposes all ORM models for easy importing and metadata registration.
"""

try:
    from app.models.alb import ALB, ALBListener, ALBRule, TargetGroup
    from app.models.audit import AuditEntry
    from app.models.backup import BackupRecord
    from app.models.instance import EC2Instance
    from app.models.job import Job, JobStep
    from app.models.promotion import PromotionPlan, PromotionStep
    from app.models.rds import RDSInstance
    from app.models.scan import ScanFinding, ScanRun
    from app.models.site import Domain, WordPressSite
    from app.models.topology import DriftFinding, TrafficPath
    from app.models.user import User
    from app.models.workspace import WorkspaceConfig
except ImportError:
    from backend.app.models.alb import ALB, ALBListener, ALBRule, TargetGroup
    from backend.app.models.audit import AuditEntry
    from backend.app.models.backup import BackupRecord
    from backend.app.models.instance import EC2Instance
    from backend.app.models.job import Job, JobStep
    from backend.app.models.promotion import PromotionPlan, PromotionStep
    from backend.app.models.rds import RDSInstance
    from backend.app.models.scan import ScanFinding, ScanRun
    from backend.app.models.site import Domain, WordPressSite
    from backend.app.models.topology import DriftFinding, TrafficPath
    from backend.app.models.user import User
    from backend.app.models.workspace import WorkspaceConfig

__all__ = [
    "WorkspaceConfig",
    "User",
    "EC2Instance",
    "ALB",
    "ALBListener",
    "ALBRule",
    "TargetGroup",
    "RDSInstance",
    "WordPressSite",
    "Domain",
    "TrafficPath",
    "DriftFinding",
    "ScanRun",
    "ScanFinding",
    "BackupRecord",
    "PromotionPlan",
    "PromotionStep",
    "Job",
    "JobStep",
    "AuditEntry",
]
