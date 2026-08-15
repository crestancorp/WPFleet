"""Unit tests verifying explicit eager loading of relationships in infrastructure reconciliation."""

from datetime import datetime, timezone
import json
import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import MissingGreenlet
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import selectinload

try:
    from app.database import Base
    from app.api.discovery import reconcile_infrastructure
    from app.models.alb import ALB, ALBListener, ALBRule, TargetGroup
    from app.models.instance import EC2Instance
    from app.models.rds import RDSInstance
    from app.models.site import Domain, WordPressSite
    from app.models.topology import TrafficPath
except ImportError:
    from backend.app.database import Base
    from backend.app.api.discovery import reconcile_infrastructure
    from backend.app.models.alb import ALB, ALBListener, ALBRule, TargetGroup
    from backend.app.models.instance import EC2Instance
    from backend.app.models.rds import RDSInstance
    from backend.app.models.site import Domain, WordPressSite
    from backend.app.models.topology import TrafficPath


@pytest.fixture
async def test_engine():
    """Create an isolated in-memory SQLite async engine for test runs."""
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
async def session_factory(test_engine):
    """Return an async session factory bound to the in-memory engine."""
    return async_sessionmaker(
        bind=test_engine,
        expire_on_commit=False,
        class_=AsyncSession,
    )


@pytest.mark.asyncio
async def test_wordpress_site_eager_load_in_fresh_session(session_factory):
    """Verify that selectinload(WordPressSite.instance) loads the EC2Instance relationship in a fresh session with no prior queries."""
    now = datetime.now(timezone.utc)

    # 1. Seed data in a setup session and close it
    async with session_factory() as session:
        ec2 = EC2Instance(
            instance_id="i-eagerload001",
            hostname="web-eager.internal",
            private_ip="10.0.1.99",
            public_ip="54.200.1.99",
            state="running",
            intended_role="production",
            operator_confirmed=True,
            discovered_at=now,
            updated_at=now,
        )
        session.add(ec2)
        await session.flush()

        site = WordPressSite(
            instance_id=ec2.id,
            site_slug="eagersite",
            doc_root="/var/www/eagersite",
            db_host="rds-eager.internal:3306",
            status="active",
            discovered_at=now,
            updated_at=now,
        )
        session.add(site)
        await session.flush()

        dom = Domain(
            site_id=site.id,
            domain_name="eagersite.example.com",
            domain_class="primary-prod",
            is_apex=False,
            discovered_at=now,
        )
        session.add(dom)
        await session.commit()

    # 2. In a completely fresh session (empty identity map, no prior EC2 query)
    async with session_factory() as fresh_session:
        stmt = select(WordPressSite).options(
            selectinload(WordPressSite.domains),
            selectinload(WordPressSite.instance),
        )
        res = await fresh_session.execute(stmt)
        sites = list(res.scalars().all())

        assert len(sites) == 1
        loaded_site = sites[0]

        # Verify instance is eagerly loaded and properties are accessible without missing greenlet
        assert loaded_site.instance is not None
        assert loaded_site.instance.instance_id == "i-eagerload001"
        assert loaded_site.instance.hostname == "web-eager.internal"
        assert loaded_site.instance.private_ip == "10.0.1.99"

        # Verify domains is also eagerly loaded
        assert len(loaded_site.domains) == 1
        assert loaded_site.domains[0].domain_name == "eagersite.example.com"


@pytest.mark.asyncio
async def test_lazy_load_without_selectinload_fails_in_fresh_session(session_factory):
    """Demonstrate that accessing site.instance in a fresh async session without selectinload raises MissingGreenlet."""
    now = datetime.now(timezone.utc)

    # 1. Seed data in a setup session
    async with session_factory() as session:
        ec2 = EC2Instance(
            instance_id="i-lazyfail002",
            hostname="web-lazy.internal",
            private_ip="10.0.1.100",
            state="running",
            intended_role="production",
            discovered_at=now,
            updated_at=now,
        )
        session.add(ec2)
        await session.flush()

        site = WordPressSite(
            instance_id=ec2.id,
            site_slug="lazysite",
            doc_root="/var/www/lazysite",
            discovered_at=now,
            updated_at=now,
        )
        session.add(site)
        await session.commit()

    # 2. In a fresh session without selectinload on instance
    async with session_factory() as fresh_session:
        stmt = select(WordPressSite)  # No selectinload(WordPressSite.instance)
        res = await fresh_session.execute(stmt)
        sites = list(res.scalars().all())

        assert len(sites) == 1
        loaded_site = sites[0]

        # Accessing site.instance without greenlet context / eager load should fail in async SQLAlchemy
        with pytest.raises(MissingGreenlet):
            _ = loaded_site.instance.instance_id


@pytest.mark.asyncio
async def test_reconcile_infrastructure_eager_load_resolves_topology(session_factory):
    """Verify that reconcile_infrastructure successfully correlates sites to target instances and resolves doc_root / db_endpoint."""
    now = datetime.now(timezone.utc)

    # Seed full infrastructure graph
    async with session_factory() as session:
        ec2 = EC2Instance(
            instance_id="i-rec-eager-003",
            hostname="wp-node-1.internal",
            private_ip="10.0.2.15",
            public_ip="54.200.2.15",
            state="running",
            intended_role="production",
            operator_confirmed=True,
            discovered_at=now,
            updated_at=now,
        )
        session.add(ec2)
        await session.flush()

        tg = TargetGroup(
            arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:targetgroup/tg-rec-eager/001",
            name="tg-rec-eager",
            protocol="HTTP",
            port=80,
            targets_json=json.dumps([{"id": "i-rec-eager-003", "port": 80, "state": "healthy"}]),
            discovered_at=now,
        )
        session.add(tg)
        await session.flush()

        alb = ALB(
            arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:loadbalancer/app/alb-rec-eager/001",
            name="alb-rec-eager",
            dns_name="alb-rec-eager.elb.amazonaws.com",
            scheme="internet-facing",
            state="active",
            alb_type="application",
            discovered_at=now,
        )
        session.add(alb)
        await session.flush()

        listener = ALBListener(
            alb_id=alb.id,
            arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:listener/app/alb-rec-eager/001/443",
            port=443,
            protocol="HTTPS",
            default_action_type="forward",
            target_group_arn=tg.arn,
            discovered_at=now,
        )
        session.add(listener)
        await session.flush()

        rule = ALBRule(
            listener_id=listener.id,
            arn="arn:aws:elasticloadbalancing:us-west-2:123456789012:listener-rule/app/alb-rec-eager/001/443/r1",
            priority="1",
            conditions_json=json.dumps([{"Field": "host-header", "Values": ["app.example.com"]}]),
            actions_json=json.dumps([{"Type": "forward", "TargetGroupArn": tg.arn}]),
            discovered_at=now,
        )
        session.add(rule)

        rds = RDSInstance(
            db_instance_identifier="rds-rec-mysql",
            endpoint_address="mysql.db.internal",
            port=3306,
            engine="mysql",
            status="available",
            intended_role="production",
            discovered_at=now,
            updated_at=now,
        )
        session.add(rds)

        site = WordPressSite(
            instance_id=ec2.id,
            site_slug="app-blog",
            doc_root="/var/www/app_blog",
            db_host="mysql.db.internal",
            status="active",
            discovered_at=now,
            updated_at=now,
        )
        session.add(site)
        await session.commit()

    # Reconcile in a completely fresh session
    async with session_factory() as reconcile_session:
        stats = await reconcile_infrastructure(reconcile_session)
        assert stats["target_groups_updated"] >= 1
        assert stats["traffic_paths_updated"] >= 1

        # Check that TrafficPath was constructed with proper doc_root and db_endpoint from WordPressSite
        res_tp = await reconcile_session.execute(
            select(TrafficPath).where(TrafficPath.domain_name == "app.example.com")
        )
        tp = res_tp.scalar_one_or_none()
        assert tp is not None
        assert tp.doc_root == "/var/www/app_blog"
        assert tp.db_endpoint == "mysql.db.internal"
        assert tp.instance_id == "i-rec-eager-003"
        assert tp.instance_private_ip == "10.0.2.15"
        assert tp.path_status == "valid"
