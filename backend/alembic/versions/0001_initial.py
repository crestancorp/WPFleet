"""0001_initial

Revision ID: 0001_initial
Revises: 
Create Date: 2026-08-14 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. workspace_configs
    op.create_table(
        "workspace_configs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("aws_account_id", sa.String(length=32), nullable=True),
        sa.Column("aws_region", sa.String(length=32), nullable=False),
        sa.Column("dev_alb_arn", sa.String(length=255), nullable=True),
        sa.Column("prod_alb_arn", sa.String(length=255), nullable=True),
        sa.Column("backup_s3_bucket", sa.String(length=255), nullable=True),
        sa.Column("is_configured", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    # 2. users
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("username", sa.String(length=100), nullable=False),
        sa.Column("hashed_password", sa.String(length=255), nullable=False),
        sa.Column("role", sa.String(length=50), nullable=False),
        sa.Column("totp_secret", sa.String(length=64), nullable=True),
        sa.Column("totp_enabled", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_users_username"), "users", ["username"], unique=True)

    # 3. ec2_instances
    op.create_table(
        "ec2_instances",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("instance_id", sa.String(length=50), nullable=False),
        sa.Column("hostname", sa.String(length=255), nullable=True),
        sa.Column("private_ip", sa.String(length=50), nullable=True),
        sa.Column("public_ip", sa.String(length=50), nullable=True),
        sa.Column("vpc_id", sa.String(length=50), nullable=True),
        sa.Column("subnet_id", sa.String(length=50), nullable=True),
        sa.Column("instance_type", sa.String(length=50), nullable=True),
        sa.Column("state", sa.String(length=50), nullable=False),
        sa.Column("intended_role", sa.String(length=50), nullable=False),
        sa.Column("placement_type", sa.String(length=50), nullable=False),
        sa.Column("operator_confirmed", sa.Boolean(), nullable=False),
        sa.Column("ssm_status", sa.String(length=50), nullable=False),
        sa.Column("ssm_agent_version", sa.String(length=50), nullable=True),
        sa.Column("ssm_last_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tags_json", sa.Text(), nullable=True),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_ec2_instances_instance_id"), "ec2_instances", ["instance_id"], unique=True)

    # 4. albs
    op.create_table(
        "albs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("arn", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("dns_name", sa.String(length=255), nullable=False),
        sa.Column("scheme", sa.String(length=50), nullable=False),
        sa.Column("vpc_id", sa.String(length=50), nullable=True),
        sa.Column("state", sa.String(length=50), nullable=False),
        sa.Column("alb_type", sa.String(length=50), nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_albs_arn"), "albs", ["arn"], unique=True)

    # 5. target_groups
    op.create_table(
        "target_groups",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("arn", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("protocol", sa.String(length=20), nullable=True),
        sa.Column("port", sa.Integer(), nullable=True),
        sa.Column("vpc_id", sa.String(length=50), nullable=True),
        sa.Column("target_type", sa.String(length=50), nullable=True),
        sa.Column("health_check_path", sa.String(length=255), nullable=True),
        sa.Column("targets_json", sa.Text(), nullable=True),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_target_groups_arn"), "target_groups", ["arn"], unique=True)

    # 6. rds_instances
    op.create_table(
        "rds_instances",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("db_instance_identifier", sa.String(length=255), nullable=False),
        sa.Column("endpoint_address", sa.String(length=255), nullable=True),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("engine", sa.String(length=50), nullable=False),
        sa.Column("engine_version", sa.String(length=50), nullable=True),
        sa.Column("db_instance_class", sa.String(length=50), nullable=True),
        sa.Column("db_name", sa.String(length=100), nullable=True),
        sa.Column("master_username", sa.String(length=100), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("vpc_id", sa.String(length=50), nullable=True),
        sa.Column("intended_role", sa.String(length=50), nullable=False),
        sa.Column("operator_confirmed", sa.Boolean(), nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_rds_instances_db_instance_identifier"), "rds_instances", ["db_instance_identifier"], unique=True)

    # 7. traffic_paths
    op.create_table(
        "traffic_paths",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("domain_name", sa.String(length=255), nullable=False),
        sa.Column("apex_domain", sa.String(length=255), nullable=True),
        sa.Column("dns_status", sa.String(length=50), nullable=False),
        sa.Column("dns_target", sa.String(length=255), nullable=True),
        sa.Column("alb_arn", sa.String(length=255), nullable=True),
        sa.Column("alb_name", sa.String(length=255), nullable=True),
        sa.Column("listener_port", sa.Integer(), nullable=True),
        sa.Column("rule_priority", sa.String(length=20), nullable=True),
        sa.Column("target_group_arn", sa.String(length=255), nullable=True),
        sa.Column("instance_id", sa.String(length=50), nullable=True),
        sa.Column("instance_private_ip", sa.String(length=50), nullable=True),
        sa.Column("doc_root", sa.String(length=255), nullable=True),
        sa.Column("db_endpoint", sa.String(length=255), nullable=True),
        sa.Column("path_status", sa.String(length=50), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_traffic_paths_domain_name"), "traffic_paths", ["domain_name"], unique=False)

    # 8. drift_findings
    op.create_table(
        "drift_findings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("finding_type", sa.String(length=100), nullable=False),
        sa.Column("severity", sa.String(length=50), nullable=False),
        sa.Column("domain_name", sa.String(length=255), nullable=True),
        sa.Column("intended_role", sa.String(length=50), nullable=True),
        sa.Column("observed_resource", sa.String(length=255), nullable=True),
        sa.Column("details_json", sa.Text(), nullable=True),
        sa.Column("acknowledged", sa.Boolean(), nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    # 9. jobs
    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("job_type", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("target_id", sa.String(length=100), nullable=True),
        sa.Column("target_type", sa.String(length=50), nullable=True),
        sa.Column("initiated_by", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )

    # 10. audit_entries
    op.create_table(
        "audit_entries",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("actor", sa.String(length=100), nullable=False),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("resource_type", sa.String(length=100), nullable=False),
        sa.Column("resource_id", sa.String(length=100), nullable=True),
        sa.Column("details_json", sa.Text(), nullable=True),
        sa.Column("ip_address", sa.String(length=50), nullable=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    # 11. alb_listeners (FK -> albs)
    op.create_table(
        "alb_listeners",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("alb_id", sa.Integer(), nullable=False),
        sa.Column("arn", sa.String(length=255), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("protocol", sa.String(length=20), nullable=False),
        sa.Column("ssl_policy", sa.String(length=100), nullable=True),
        sa.Column("default_action_type", sa.String(length=50), nullable=False),
        sa.Column("target_group_arn", sa.String(length=255), nullable=True),
        sa.Column("certificate_arns_json", sa.Text(), nullable=True),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["alb_id"], ["albs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_alb_listeners_arn"), "alb_listeners", ["arn"], unique=True)

    # 12. alb_rules (FK -> alb_listeners)
    op.create_table(
        "alb_rules",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("listener_id", sa.Integer(), nullable=False),
        sa.Column("arn", sa.String(length=255), nullable=False),
        sa.Column("priority", sa.String(length=20), nullable=False),
        sa.Column("conditions_json", sa.Text(), nullable=True),
        sa.Column("actions_json", sa.Text(), nullable=True),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["listener_id"], ["alb_listeners.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_alb_rules_arn"), "alb_rules", ["arn"], unique=True)

    # 13. wordpress_sites (FK -> ec2_instances)
    op.create_table(
        "wordpress_sites",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("instance_id", sa.Integer(), nullable=False),
        sa.Column("site_slug", sa.String(length=100), nullable=False),
        sa.Column("doc_root", sa.String(length=255), nullable=False),
        sa.Column("runtime_model", sa.String(length=50), nullable=False),
        sa.Column("php_version", sa.String(length=20), nullable=True),
        sa.Column("fpm_socket", sa.String(length=255), nullable=True),
        sa.Column("fpm_user", sa.String(length=50), nullable=True),
        sa.Column("apache_vhost_path", sa.String(length=255), nullable=True),
        sa.Column("wp_version", sa.String(length=20), nullable=True),
        sa.Column("multisite", sa.Boolean(), nullable=False),
        sa.Column("table_prefix", sa.String(length=50), nullable=False),
        sa.Column("db_name", sa.String(length=100), nullable=True),
        sa.Column("db_user", sa.String(length=100), nullable=True),
        sa.Column("db_host", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["instance_id"], ["ec2_instances.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_wordpress_sites_instance_id"), "wordpress_sites", ["instance_id"], unique=False)
    op.create_index(op.f("ix_wordpress_sites_site_slug"), "wordpress_sites", ["site_slug"], unique=False)

    # 14. domains (FK -> wordpress_sites)
    op.create_table(
        "domains",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("site_id", sa.Integer(), nullable=False),
        sa.Column("domain_name", sa.String(length=255), nullable=False),
        sa.Column("domain_class", sa.String(length=50), nullable=False),
        sa.Column("is_apex", sa.Boolean(), nullable=False),
        sa.Column("ssl_status", sa.String(length=50), nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["site_id"], ["wordpress_sites.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_domains_domain_name"), "domains", ["domain_name"], unique=True)
    op.create_index(op.f("ix_domains_site_id"), "domains", ["site_id"], unique=False)

    # 15. scan_runs (FK -> wordpress_sites)
    op.create_table(
        "scan_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("site_id", sa.Integer(), nullable=False),
        sa.Column("scan_type", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary_json", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["site_id"], ["wordpress_sites.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_scan_runs_site_id"), "scan_runs", ["site_id"], unique=False)

    # 16. scan_findings (FK -> scan_runs)
    op.create_table(
        "scan_findings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("scan_run_id", sa.Integer(), nullable=False),
        sa.Column("finding_type", sa.String(length=100), nullable=False),
        sa.Column("severity", sa.String(length=50), nullable=False),
        sa.Column("file_path", sa.String(length=500), nullable=True),
        sa.Column("details_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["scan_run_id"], ["scan_runs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_scan_findings_scan_run_id"), "scan_findings", ["scan_run_id"], unique=False)

    # 17. backup_records (FK -> wordpress_sites)
    op.create_table(
        "backup_records",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("site_id", sa.Integer(), nullable=False),
        sa.Column("backup_type", sa.String(length=50), nullable=False),
        sa.Column("s3_bucket", sa.String(length=255), nullable=False),
        sa.Column("s3_key", sa.String(length=500), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=True),
        sa.Column("sha256_checksum", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["site_id"], ["wordpress_sites.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_backup_records_site_id"), "backup_records", ["site_id"], unique=False)

    # 18. promotion_plans (FK -> wordpress_sites, ec2_instances)
    op.create_table(
        "promotion_plans",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source_site_id", sa.Integer(), nullable=False),
        sa.Column("target_instance_id", sa.Integer(), nullable=False),
        sa.Column("plan_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["source_site_id"], ["wordpress_sites.id"]),
        sa.ForeignKeyConstraint(["target_instance_id"], ["ec2_instances.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_promotion_plans_source_site_id"), "promotion_plans", ["source_site_id"], unique=False)
    op.create_index(op.f("ix_promotion_plans_target_instance_id"), "promotion_plans", ["target_instance_id"], unique=False)

    # 19. promotion_steps (FK -> promotion_plans)
    op.create_table(
        "promotion_steps",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("promotion_plan_id", sa.Integer(), nullable=False),
        sa.Column("step_name", sa.String(length=100), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("log_output", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["promotion_plan_id"], ["promotion_plans.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_promotion_steps_promotion_plan_id"), "promotion_steps", ["promotion_plan_id"], unique=False)

    # 20. job_steps (FK -> jobs)
    op.create_table(
        "job_steps",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column("step_name", sa.String(length=100), nullable=False),
        sa.Column("step_order", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("log_output", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["job_id"], ["jobs.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_job_steps_job_id"), "job_steps", ["job_id"], unique=False)


def downgrade() -> None:
    # Drop in reverse order of creation and dependencies
    op.drop_index(op.f("ix_job_steps_job_id"), table_name="job_steps")
    op.drop_table("job_steps")

    op.drop_index(op.f("ix_promotion_steps_promotion_plan_id"), table_name="promotion_steps")
    op.drop_table("promotion_steps")

    op.drop_index(op.f("ix_promotion_plans_target_instance_id"), table_name="promotion_plans")
    op.drop_index(op.f("ix_promotion_plans_source_site_id"), table_name="promotion_plans")
    op.drop_table("promotion_plans")

    op.drop_index(op.f("ix_backup_records_site_id"), table_name="backup_records")
    op.drop_table("backup_records")

    op.drop_index(op.f("ix_scan_findings_scan_run_id"), table_name="scan_findings")
    op.drop_table("scan_findings")

    op.drop_index(op.f("ix_scan_runs_site_id"), table_name="scan_runs")
    op.drop_table("scan_runs")

    op.drop_index(op.f("ix_domains_site_id"), table_name="domains")
    op.drop_index(op.f("ix_domains_domain_name"), table_name="domains")
    op.drop_table("domains")

    op.drop_index(op.f("ix_wordpress_sites_site_slug"), table_name="wordpress_sites")
    op.drop_index(op.f("ix_wordpress_sites_instance_id"), table_name="wordpress_sites")
    op.drop_table("wordpress_sites")

    op.drop_index(op.f("ix_alb_rules_arn"), table_name="alb_rules")
    op.drop_table("alb_rules")

    op.drop_index(op.f("ix_alb_listeners_arn"), table_name="alb_listeners")
    op.drop_table("alb_listeners")

    op.drop_table("audit_entries")
    op.drop_table("jobs")
    op.drop_table("drift_findings")

    op.drop_index(op.f("ix_traffic_paths_domain_name"), table_name="traffic_paths")
    op.drop_table("traffic_paths")

    op.drop_index(op.f("ix_rds_instances_db_instance_identifier"), table_name="rds_instances")
    op.drop_table("rds_instances")

    op.drop_index(op.f("ix_target_groups_arn"), table_name="target_groups")
    op.drop_table("target_groups")

    op.drop_index(op.f("ix_albs_arn"), table_name="albs")
    op.drop_table("albs")

    op.drop_index(op.f("ix_ec2_instances_instance_id"), table_name="ec2_instances")
    op.drop_table("ec2_instances")

    op.drop_index(op.f("ix_users_username"), table_name="users")
    op.drop_table("users")

    op.drop_table("workspace_configs")
