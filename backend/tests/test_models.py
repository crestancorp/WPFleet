"""Unit tests for WPFleet SQLAlchemy models."""

from datetime import datetime, timezone
import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload

from app.database import Base
from app.models import (
    ALB,
    ALBListener,
    ALBRule,
    AuditEntry,
    BackupRecord,
    Domain,
    DriftFinding,
    EC2Instance,
    Job,
    JobStep,
    PromotionPlan,
    PromotionStep,
    RDSInstance,
    ScanFinding,
    ScanRun,
    TargetGroup,
    TrafficPath,
    User,
    WordPressSite,
    WorkspaceConfig,
)


@pytest.fixture
async def async_engine():
    """Create an in-memory SQLite async engine with foreign keys enabled."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)

    @event.listens_for(engine.sync_engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield engine

    await engine.dispose()


@pytest.fixture
async def db_session(async_engine):
    """Provide a transactional AsyncSession for test cases."""
    session_factory = async_sessionmaker(
        bind=async_engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )
    async with session_factory() as session:
        yield session


async def test_all_models_import_and_metadata_registered():
    """Verify that all 13 models register their tables in Base.metadata."""
    table_names = set(Base.metadata.tables.keys())
    expected_tables = {
        "workspace_configs",
        "users",
        "ec2_instances",
        "albs",
        "alb_listeners",
        "alb_rules",
        "target_groups",
        "rds_instances",
        "wordpress_sites",
        "domains",
        "traffic_paths",
        "drift_findings",
        "scan_runs",
        "scan_findings",
        "backup_records",
        "promotion_plans",
        "promotion_steps",
        "jobs",
        "job_steps",
        "audit_entries",
    }
    for expected in expected_tables:
        assert expected in table_names, f"Table {expected} missing from Base.metadata"


async def test_persist_all_models_single_rows(db_session: AsyncSession):
    """Instantiate and persist one row per model against an in-memory SQLite DB."""
    # 1. WorkspaceConfig
    ws = WorkspaceConfig(
        aws_account_id="123456789012",
        aws_region="us-west-2",
        dev_alb_arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:loadbalancer/app/dev-alb/111",
        prod_alb_arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:loadbalancer/app/prod-alb/222",
        backup_s3_bucket="wpfleet-backups-bucket",
        is_configured=True,
    )
    db_session.add(ws)

    # 2. User
    user = User(
        username="admin_user",
        hashed_password="secure_hashed_password",
        role="admin",
        totp_secret="JBSWY3DPEHPK3PXP",
        totp_enabled=True,
        is_active=True,
    )
    db_session.add(user)

    # 3. EC2Instance
    ec2 = EC2Instance(
        instance_id="i-0123456789abcdef0",
        hostname="wp-node-1.internal",
        private_ip="10.0.1.15",
        public_ip="54.214.10.20",
        vpc_id="vpc-01234567",
        subnet_id="subnet-01234567",
        instance_type="t3.medium",
        state="running",
        intended_role="prod",
        placement_type="shared",
        operator_confirmed=True,
        ssm_status="online",
        ssm_agent_version="3.2.1",
        tags_json='{"Environment": "prod", "Name": "WP-Prod-01"}',
    )
    db_session.add(ec2)
    await db_session.flush()

    # 4. ALB, ALBListener, ALBRule, TargetGroup
    alb = ALB(
        arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:loadbalancer/app/prod-alb/222",
        name="prod-alb",
        dns_name="prod-alb-123456.us-west-2.elb.amazonaws.com",
        scheme="internet-facing",
        vpc_id="vpc-01234567",
        state="active",
        alb_type="application",
    )
    db_session.add(alb)
    await db_session.flush()

    listener = ALBListener(
        alb_id=alb.id,
        arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:listener/app/prod-alb/222/333",
        port=443,
        protocol="HTTPS",
        ssl_policy="ELBSecurityPolicy-TLS13-1-2-2021-06",
        default_action_type="forward",
        target_group_arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:targetgroup/tg-prod/444",
        certificate_arns_json='["arn:aws:acm:us-west-2:123456789012:certificate/cert-1"]',
    )
    db_session.add(listener)
    await db_session.flush()

    rule = ALBRule(
        listener_id=listener.id,
        arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:listener-rule/app/prod-alb/222/333/555",
        priority="10",
        conditions_json='[{"field": "host-header", "values": ["example.com"]}]',
        actions_json='[{"type": "forward", "target_group_arn": "arn:aws:...:targetgroup/tg-prod/444"}]',
    )
    db_session.add(rule)

    tg = TargetGroup(
        arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:targetgroup/tg-prod/444",
        name="tg-prod",
        protocol="HTTP",
        port=80,
        vpc_id="vpc-01234567",
        target_type="instance",
        health_check_path="/healthz",
        targets_json='[{"id": "i-0123456789abcdef0", "port": 80, "health": "healthy"}]',
    )
    db_session.add(tg)

    # 5. RDSInstance
    rds = RDSInstance(
        db_instance_identifier="rds-prod-mysql",
        endpoint_address="rds-prod.c12345.us-west-2.rds.amazonaws.com",
        port=3306,
        engine="mysql",
        engine_version="8.0.35",
        db_instance_class="db.t3.large",
        db_name="wp_prod_db",
        master_username="admin",
        status="available",
        vpc_id="vpc-01234567",
        intended_role="prod",
        operator_confirmed=True,
    )
    db_session.add(rds)

    # 6. WordPressSite and Domain
    site = WordPressSite(
        instance_id=ec2.id,
        site_slug="site-alpha",
        doc_root="/var/www/html/alpha",
        runtime_model="hardened",
        php_version="8.2",
        fpm_socket="/run/php/php8.2-fpm-alpha.sock",
        fpm_user="wp_alpha",
        apache_vhost_path="/etc/apache2/sites-available/alpha.conf",
        wp_version="6.5.2",
        multisite=False,
        table_prefix="wp_",
        db_name="wp_alpha",
        db_user="wp_alpha_user",
        db_host="rds-prod.c12345.us-west-2.rds.amazonaws.com",
        status="active",
    )
    db_session.add(site)
    await db_session.flush()

    domain = Domain(
        site_id=site.id,
        domain_name="alpha.ucsd.edu",
        domain_class="primary-prod",
        is_apex=False,
        ssl_status="valid",
    )
    db_session.add(domain)

    # 7. Topology models (TrafficPath and DriftFinding)
    tp = TrafficPath(
        domain_name="alpha.ucsd.edu",
        apex_domain="ucsd.edu",
        dns_status="canonical_cname",
        dns_target="prod-alb-123456.us-west-2.elb.amazonaws.com",
        alb_arn=alb.arn,
        alb_name="prod-alb",
        listener_port=443,
        rule_priority="10",
        target_group_arn=tg.arn,
        instance_id=ec2.instance_id,
        instance_private_ip="10.0.1.15",
        doc_root="/var/www/html/alpha",
        db_endpoint=rds.endpoint_address,
        path_status="valid",
    )
    db_session.add(tp)

    drift = DriftFinding(
        finding_type="orphaned_rule",
        severity="high",
        domain_name="beta.ucsd.edu",
        intended_role="prod",
        observed_resource="arn:aws:...:listener-rule/999",
        details_json='{"issue": "Target group has no healthy instances"}',
        acknowledged=False,
    )
    db_session.add(drift)

    # 8. Scan models (ScanRun and ScanFinding)
    scan = ScanRun(
        site_id=site.id,
        scan_type="full",
        status="completed",
        summary_json='{"total_files": 4500, "modified_core": 0, "suspicious_php": 0}',
    )
    db_session.add(scan)
    await db_session.flush()

    finding = ScanFinding(
        scan_run_id=scan.id,
        finding_type="permission_warning",
        severity="low",
        file_path="/var/www/html/alpha/wp-config.php",
        details_json='{"mode": "0644", "expected": "0400"}',
    )
    db_session.add(finding)

    # 9. BackupRecord
    backup = BackupRecord(
        site_id=site.id,
        backup_type="full",
        s3_bucket="wpfleet-backups-bucket",
        s3_key="backups/alpha/2026-08-14-full.tar.gz",
        file_size_bytes=104857600,
        sha256_checksum="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    )
    db_session.add(backup)

    # 10. PromotionPlan and PromotionStep
    plan = PromotionPlan(
        source_site_id=site.id,
        target_instance_id=ec2.id,
        plan_json='{"strategy": "rsync_and_db_dump", "dry_run": true}',
        status="draft",
    )
    db_session.add(plan)
    await db_session.flush()

    step = PromotionStep(
        promotion_plan_id=plan.id,
        step_name="pre_promotion_backup",
        step_order=1,
        status="pending",
        log_output="Awaiting execution trigger...",
    )
    db_session.add(step)

    # 11. Job and JobStep
    job = Job(
        job_type="discovery",
        status="running",
        target_id="all",
        target_type="aws_region",
        initiated_by="operator1",
        heartbeat_at=datetime.now(timezone.utc),
    )
    db_session.add(job)
    await db_session.flush()

    job_step = JobStep(
        job_id=job.id,
        step_name="enumerate_ec2",
        step_order=1,
        status="succeeded",
        log_output="Discovered 4 EC2 instances in us-west-2",
    )
    db_session.add(job_step)

    # 12. AuditEntry
    audit = AuditEntry(
        actor="operator1",
        action="site.create",
        resource_type="site",
        resource_id=str(site.id),
        details_json='{"site_slug": "site-alpha"}',
        ip_address="192.168.1.50",
    )
    db_session.add(audit)

    await db_session.commit()

    # Query back each entity and verify persistence
    res_ws = (await db_session.execute(select(WorkspaceConfig))).scalar_one()
    assert res_ws.aws_account_id == "123456789012"
    assert res_ws.is_configured is True
    assert res_ws.created_at is not None

    res_user = (await db_session.execute(select(User).where(User.username == "admin_user"))).scalar_one()
    assert res_user.role == "admin"
    assert res_user.totp_enabled is True

    res_ec2 = (await db_session.execute(select(EC2Instance).where(EC2Instance.instance_id == "i-0123456789abcdef0"))).scalar_one()
    assert res_ec2.intended_role == "prod"

    res_alb = (await db_session.execute(select(ALB))).scalar_one()
    assert res_alb.name == "prod-alb"

    res_tg = (await db_session.execute(select(TargetGroup))).scalar_one()
    assert res_tg.name == "tg-prod"

    res_rds = (await db_session.execute(select(RDSInstance))).scalar_one()
    assert res_rds.port == 3306

    res_site = (await db_session.execute(select(WordPressSite))).scalar_one()
    assert res_site.site_slug == "site-alpha"

    res_dom = (await db_session.execute(select(Domain))).scalar_one()
    assert res_dom.domain_name == "alpha.ucsd.edu"

    res_tp = (await db_session.execute(select(TrafficPath))).scalar_one()
    assert res_tp.path_status == "valid"

    res_drift = (await db_session.execute(select(DriftFinding))).scalar_one()
    assert res_drift.severity == "high"

    res_scan = (await db_session.execute(select(ScanRun))).scalar_one()
    assert res_scan.scan_type == "full"

    res_finding = (await db_session.execute(select(ScanFinding))).scalar_one()
    assert res_finding.finding_type == "permission_warning"

    res_backup = (await db_session.execute(select(BackupRecord))).scalar_one()
    assert res_backup.file_size_bytes == 104857600

    res_plan = (await db_session.execute(select(PromotionPlan))).scalar_one()
    assert res_plan.status == "draft"

    res_job = (await db_session.execute(select(Job))).scalar_one()
    assert res_job.job_type == "discovery"

    res_audit = (await db_session.execute(select(AuditEntry))).scalar_one()
    assert res_audit.actor == "operator1"
    assert res_audit.timestamp is not None


async def test_fk_relationships_resolve(db_session: AsyncSession):
    """Verify Foreign Key relationships load linked models bidirectionally."""
    # Create EC2 instance
    ec2 = EC2Instance(
        instance_id="i-relation-test-01",
        state="running",
    )
    db_session.add(ec2)
    await db_session.flush()

    # Create WordPress site linked to EC2
    site = WordPressSite(
        instance_id=ec2.id,
        site_slug="rel-site",
        doc_root="/var/www/html/rel",
    )
    db_session.add(site)
    await db_session.flush()

    # Create Domains linked to site
    d1 = Domain(site_id=site.id, domain_name="rel1.ucsd.edu")
    d2 = Domain(site_id=site.id, domain_name="rel2.ucsd.edu")
    db_session.add_all([d1, d2])

    # Create BackupRecord linked to site
    backup = BackupRecord(
        site_id=site.id,
        backup_type="database",
        s3_bucket="wpfleet-backups",
        s3_key="backups/rel/db.sql.gz",
    )
    db_session.add(backup)

    # Create ScanRun & ScanFinding linked to site
    scan = ScanRun(site_id=site.id, scan_type="core_checksum")
    db_session.add(scan)
    await db_session.flush()

    finding = ScanFinding(
        scan_run_id=scan.id,
        finding_type="core_checksum_mismatch",
        file_path="/var/www/html/rel/wp-includes/version.php",
    )
    db_session.add(finding)

    # Create PromotionPlan & Step linked to site and target EC2
    plan = PromotionPlan(
        source_site_id=site.id,
        target_instance_id=ec2.id,
        plan_json="{}",
    )
    db_session.add(plan)
    await db_session.flush()

    step1 = PromotionStep(promotion_plan_id=plan.id, step_name="backup", step_order=1)
    step2 = PromotionStep(promotion_plan_id=plan.id, step_name="sync_files", step_order=2)
    db_session.add_all([step1, step2])

    # Create ALB, Listener, and Rule
    alb = ALB(
        arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:loadbalancer/app/rel-alb/1",
        name="rel-alb",
        dns_name="rel-alb.elb.amazonaws.com",
        scheme="internet-facing",
        state="active",
    )
    db_session.add(alb)
    await db_session.flush()

    listener = ALBListener(
        alb_id=alb.id,
        arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:listener/app/rel-alb/1/1",
        port=80,
        protocol="HTTP",
        default_action_type="redirect",
    )
    db_session.add(listener)
    await db_session.flush()

    rule = ALBRule(
        listener_id=listener.id,
        arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:listener-rule/app/rel-alb/1/1/1",
        priority="1",
    )
    db_session.add(rule)

    # Create Job & JobStep
    job = Job(job_type="scan")
    db_session.add(job)
    await db_session.flush()

    jstep = JobStep(job_id=job.id, step_name="run_scan_script", step_order=1)
    db_session.add(jstep)

    await db_session.commit()

    # Clear session cache to force fresh reload from SQLite
    db_session.expunge_all()

    # 1. Test WordPressSite -> EC2Instance, domains, backups, scan_runs relationships
    stmt_site = (
        select(WordPressSite)
        .where(WordPressSite.id == site.id)
        .options(
            selectinload(WordPressSite.instance),
            selectinload(WordPressSite.domains),
            selectinload(WordPressSite.backups),
            selectinload(WordPressSite.scan_runs).selectinload(ScanRun.findings),
        )
    )
    loaded_site = (await db_session.execute(stmt_site)).scalar_one()
    assert loaded_site.instance.instance_id == "i-relation-test-01"
    assert len(loaded_site.domains) == 2
    assert {d.domain_name for d in loaded_site.domains} == {"rel1.ucsd.edu", "rel2.ucsd.edu"}
    assert len(loaded_site.backups) == 1
    assert loaded_site.backups[0].s3_key == "backups/rel/db.sql.gz"
    assert len(loaded_site.scan_runs) == 1
    assert len(loaded_site.scan_runs[0].findings) == 1
    assert loaded_site.scan_runs[0].findings[0].finding_type == "core_checksum_mismatch"

    # Also test AsyncAttrs awaitable_attrs for lazy async loading
    loaded_site_bare = (
        await db_session.execute(select(WordPressSite).where(WordPressSite.id == site.id))
    ).scalar_one()
    assert (await loaded_site_bare.awaitable_attrs.instance).instance_id == "i-relation-test-01"

    # 2. Test EC2Instance -> WordPressSite relationship
    stmt_ec2 = (
        select(EC2Instance)
        .where(EC2Instance.id == ec2.id)
        .options(selectinload(EC2Instance.sites))
    )
    loaded_ec2 = (await db_session.execute(stmt_ec2)).scalar_one()
    assert len(loaded_ec2.sites) == 1
    assert loaded_ec2.sites[0].site_slug == "rel-site"

    # 3. Test ALB -> Listener -> Rule relationships
    stmt_alb = (
        select(ALB)
        .where(ALB.id == alb.id)
        .options(selectinload(ALB.listeners).selectinload(ALBListener.rules))
    )
    loaded_alb = (await db_session.execute(stmt_alb)).scalar_one()
    assert len(loaded_alb.listeners) == 1
    assert loaded_alb.listeners[0].port == 80
    assert len(loaded_alb.listeners[0].rules) == 1
    assert loaded_alb.listeners[0].rules[0].priority == "1"

    # 4. Test PromotionPlan -> Steps & Sites
    stmt_plan = (
        select(PromotionPlan)
        .where(PromotionPlan.id == plan.id)
        .options(
            selectinload(PromotionPlan.steps),
            selectinload(PromotionPlan.source_site),
            selectinload(PromotionPlan.target_instance),
        )
    )
    loaded_plan = (await db_session.execute(stmt_plan)).scalar_one()
    assert len(loaded_plan.steps) == 2
    assert [s.step_name for s in loaded_plan.steps] == ["backup", "sync_files"]
    assert loaded_plan.source_site.site_slug == "rel-site"
    assert loaded_plan.target_instance.instance_id == "i-relation-test-01"

    # 5. Test Job -> JobSteps
    stmt_job = (
        select(Job)
        .where(Job.id == job.id)
        .options(selectinload(Job.steps))
    )
    loaded_job = (await db_session.execute(stmt_job)).scalar_one()
    assert len(loaded_job.steps) == 1
    assert loaded_job.steps[0].step_name == "run_scan_script"


async def test_unique_constraint_ec2_instance_id(db_session: AsyncSession):
    """Verify duplicate instance_id on EC2Instance raises IntegrityError."""
    ec2_1 = EC2Instance(instance_id="i-dup-test-01", state="running")
    db_session.add(ec2_1)
    await db_session.commit()

    ec2_2 = EC2Instance(instance_id="i-dup-test-01", state="stopped")
    db_session.add(ec2_2)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_unique_constraint_user_username(db_session: AsyncSession):
    """Verify duplicate username on User raises IntegrityError."""
    u1 = User(username="duplicate_user", hashed_password="pw1")
    db_session.add(u1)
    await db_session.commit()

    u2 = User(username="duplicate_user", hashed_password="pw2")
    db_session.add(u2)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_unique_constraint_domain_name(db_session: AsyncSession):
    """Verify duplicate domain_name on Domain raises IntegrityError."""
    ec2 = EC2Instance(instance_id="i-dom-test-01", state="running")
    db_session.add(ec2)
    await db_session.flush()

    site = WordPressSite(instance_id=ec2.id, site_slug="dom-site", doc_root="/var/www/dom")
    db_session.add(site)
    await db_session.flush()

    d1 = Domain(site_id=site.id, domain_name="duplicate.ucsd.edu")
    db_session.add(d1)
    await db_session.commit()

    d2 = Domain(site_id=site.id, domain_name="duplicate.ucsd.edu")
    db_session.add(d2)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_unique_constraint_rds_identifier(db_session: AsyncSession):
    """Verify duplicate db_instance_identifier on RDSInstance raises IntegrityError."""
    rds1 = RDSInstance(db_instance_identifier="rds-dup-test", engine="mysql", status="available")
    db_session.add(rds1)
    await db_session.commit()

    rds2 = RDSInstance(db_instance_identifier="rds-dup-test", engine="postgres", status="available")
    db_session.add(rds2)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_unique_constraint_alb_arns(db_session: AsyncSession):
    """Verify unique ARN constraints on ALB, ALBListener, ALBRule, TargetGroup."""
    alb1 = ALB(arn="arn:dup:alb", name="alb1", dns_name="alb1.com", scheme="internal", state="active")
    db_session.add(alb1)
    await db_session.commit()

    alb2 = ALB(arn="arn:dup:alb", name="alb2", dns_name="alb2.com", scheme="internal", state="active")
    db_session.add(alb2)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    tg1 = TargetGroup(arn="arn:dup:tg", name="tg1")
    db_session.add(tg1)
    await db_session.commit()

    tg2 = TargetGroup(arn="arn:dup:tg", name="tg2")
    db_session.add(tg2)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


async def test_audit_entry_utc_timestamp(db_session: AsyncSession):
    """Verify AuditEntry stores and returns UTC timestamp correctly."""
    before = datetime.now(timezone.utc)
    audit = AuditEntry(
        actor="sec_officer",
        action="password.reset",
        resource_type="user",
        resource_id="12",
        details_json='{"reason": "routine_rotation"}',
        ip_address="10.0.0.99",
    )
    db_session.add(audit)
    await db_session.commit()
    after = datetime.now(timezone.utc)

    db_session.expunge_all()
    loaded = (await db_session.execute(select(AuditEntry).where(AuditEntry.id == audit.id))).scalar_one()

    assert loaded.actor == "sec_officer"
    assert loaded.action == "password.reset"
    assert loaded.timestamp is not None
    # Verify timestamp falls within the execution interval
    ts = loaded.timestamp
    if ts.tzinfo is None:
        # SQLite stores naive datetime, treat as UTC
        ts = ts.replace(tzinfo=timezone.utc)
    assert before <= ts <= after


async def test_default_values_on_models(db_session: AsyncSession):
    """Verify model columns populate their default values when omitted."""
    # WorkspaceConfig
    ws = WorkspaceConfig()
    db_session.add(ws)

    # User
    user = User(username="default_user", hashed_password="hash")
    db_session.add(user)

    # EC2Instance
    ec2 = EC2Instance(instance_id="i-default-test")
    db_session.add(ec2)
    await db_session.flush()

    # Site
    site = WordPressSite(instance_id=ec2.id, site_slug="default-slug", doc_root="/var/www/default")
    db_session.add(site)
    await db_session.flush()

    # Domain
    dom = Domain(site_id=site.id, domain_name="default.ucsd.edu")
    db_session.add(dom)

    # TrafficPath
    tp = TrafficPath(domain_name="default.ucsd.edu", dns_status="ok")
    db_session.add(tp)

    # DriftFinding
    drift = DriftFinding(finding_type="cert_expiring")
    db_session.add(drift)

    # PromotionPlan
    plan = PromotionPlan(source_site_id=site.id, target_instance_id=ec2.id, plan_json="{}")
    db_session.add(plan)
    await db_session.flush()

    # PromotionStep
    pstep = PromotionStep(promotion_plan_id=plan.id, step_name="step1", step_order=1)
    db_session.add(pstep)

    # Job
    job = Job(job_type="backup")
    db_session.add(job)
    await db_session.flush()

    # JobStep
    jstep = JobStep(job_id=job.id, step_name="dump_db", step_order=1)
    db_session.add(jstep)

    # ScanRun
    scan = ScanRun(site_id=site.id, scan_type="quick")
    db_session.add(scan)
    await db_session.flush()

    # ScanFinding
    sfind = ScanFinding(scan_run_id=scan.id, finding_type="suspicious_eval")
    db_session.add(sfind)

    await db_session.commit()

    # Asserts on default values
    assert ws.aws_region == "us-west-2"
    assert ws.is_configured is False
    assert user.role == "admin"
    assert user.totp_enabled is False
    assert user.is_active is True
    assert ec2.state == "pending"
    assert ec2.intended_role == "unknown"
    assert ec2.placement_type == "shared"
    assert ec2.operator_confirmed is False
    assert ec2.ssm_status == "unknown"
    assert site.runtime_model == "hardened"
    assert site.multisite is False
    assert site.table_prefix == "wp_"
    assert site.status == "active"
    assert dom.domain_class == "primary-prod"
    assert dom.is_apex is False
    assert dom.ssl_status == "unknown"
    assert tp.path_status == "valid"
    assert drift.severity == "medium"
    assert drift.acknowledged is False
    assert plan.status == "draft"
    assert pstep.status == "pending"
    assert job.status == "pending"
    assert job.initiated_by == "system"
    assert jstep.status == "pending"
    assert scan.status == "pending"
    assert sfind.severity == "medium"
