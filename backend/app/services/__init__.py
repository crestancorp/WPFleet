"""WPFleet services package."""
from app.services.alb_discovery import (
    discover_albs,
    extract_certificate_arns,
    parse_default_action,
    resolve_target_ec2_instance,
)
from app.services.aws_client import (
    get_boto3_session,
    get_client,
    get_default_boto_config,
    is_permission_error_code,
    is_permission_gap,
    safe_aws_call,
    safe_aws_wrapper,
)

from app.services.ec2_discovery import (
    classify_intended_role,
    discover_ec2_instances,
    parse_tags_dict,
)
from app.services.rds_discovery import (
    classify_rds_intended_role,
    discover_rds_instances,
    fetch_rds_instances,
    parse_rds_instance,
)

__all__ = [
    "classify_intended_role",
    "discover_ec2_instances",
    "parse_tags_dict",
    "discover_albs",
    "extract_certificate_arns",
    "parse_default_action",
    "resolve_target_ec2_instance",
    "classify_rds_intended_role",
    "discover_rds_instances",
    "fetch_rds_instances",
    "parse_rds_instance",
    "get_boto3_session",
    "get_client",
    "get_default_boto_config",
    "is_permission_error_code",
    "is_permission_gap",
    "safe_aws_call",
    "safe_aws_wrapper",
]

