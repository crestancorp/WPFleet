"""Unit tests for WPFleet Workspace Configuration and Connectivity API endpoints."""

from unittest.mock import MagicMock, patch
import pytest
from botocore.exceptions import ClientError, NoCredentialsError
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.main import app
from app.models.workspace import WorkspaceConfig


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


@pytest.fixture
async def async_client(session_factory):
    """Provide an AsyncClient with get_db overridden to use the test database."""
    async def override_get_db():
        async with session_factory() as session:
            try:
                yield session
            finally:
                await session.close()

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.clear()


# ==============================================================================
# GET /api/workspace/config Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_get_workspace_config_returns_default(async_client: AsyncClient):
    """GET /api/workspace/config creates and returns a default configuration when none exists."""
    response = await async_client.get("/api/workspace/config")
    assert response.status_code == 200

    data = response.json()
    assert "id" in data
    assert data["aws_region"] == "us-west-2"
    assert data["is_configured"] is False
    assert data["aws_account_id"] is None
    assert data["dev_alb_arn"] is None
    assert data["prod_alb_arn"] is None
    assert data["backup_s3_bucket"] == "wpfleet-backups"


@pytest.mark.asyncio
async def test_get_workspace_config_idempotent(async_client: AsyncClient):
    """Repeated GET /api/workspace/config calls return the same configuration record without duplicating."""
    res1 = await async_client.get("/api/workspace/config")
    assert res1.status_code == 200
    id1 = res1.json()["id"]

    res2 = await async_client.get("/api/workspace/config")
    assert res2.status_code == 200
    id2 = res2.json()["id"]

    assert id1 == id2


# ==============================================================================
# PUT /api/workspace/config Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_put_workspace_config_updates_and_persists(
    async_client: AsyncClient, session_factory
):
    """PUT /api/workspace/config updates AWS account ID, region, ALBs, S3 bucket, and marks is_configured=True."""
    payload = {
        "aws_account_id": "123456789012",
        "aws_region": "us-east-1",
        "dev_alb_arn": "arn:aws:elasticloadbalancing:us-east-1:123456789012:loadbalancer/app/dev-alb/111",
        "prod_alb_arn": "arn:aws:elasticloadbalancing:us-east-1:123456789012:loadbalancer/app/prod-alb/222",
        "backup_s3_bucket": "wpfleet-custom-backups-bucket",
    }

    put_res = await async_client.put("/api/workspace/config", json=payload)
    assert put_res.status_code == 200

    put_data = put_res.json()
    assert put_data["aws_account_id"] == "123456789012"
    assert put_data["aws_region"] == "us-east-1"
    assert (
        put_data["dev_alb_arn"]
        == "arn:aws:elasticloadbalancing:us-east-1:123456789012:loadbalancer/app/dev-alb/111"
    )
    assert (
        put_data["prod_alb_arn"]
        == "arn:aws:elasticloadbalancing:us-east-1:123456789012:loadbalancer/app/prod-alb/222"
    )
    assert put_data["backup_s3_bucket"] == "wpfleet-custom-backups-bucket"
    assert put_data["is_configured"] is True
    assert put_data["updated_at"] is not None

    # Query directly from DB to verify persistence
    async with session_factory() as session:
        records = (await session.execute(select(WorkspaceConfig))).scalars().all()
        assert len(records) == 1
        ws = records[0]
        assert ws.aws_account_id == "123456789012"
        assert ws.aws_region == "us-east-1"
        assert ws.is_configured is True

    # Retrieve via GET to verify returned state
    get_res = await async_client.get("/api/workspace/config")
    assert get_res.status_code == 200
    assert get_res.json() == put_data


@pytest.mark.asyncio
async def test_put_workspace_config_partial_update(async_client: AsyncClient):
    """PUT /api/workspace/config supports updating individual fields while preserving existing values."""
    # First set initial config
    await async_client.put(
        "/api/workspace/config",
        json={
            "aws_account_id": "111122223333",
            "aws_region": "us-west-2",
            "backup_s3_bucket": "init-bucket",
        },
    )

    # Perform partial update
    update_res = await async_client.put(
        "/api/workspace/config",
        json={
            "dev_alb_arn": "arn:aws:elasticloadbalancing:us-west-2:111122223333:loadbalancer/app/dev/1",
        },
    )
    assert update_res.status_code == 200
    data = update_res.json()
    assert data["aws_account_id"] == "111122223333"
    assert data["aws_region"] == "us-west-2"
    assert (
        data["dev_alb_arn"]
        == "arn:aws:elasticloadbalancing:us-west-2:111122223333:loadbalancer/app/dev/1"
    )
    assert data["backup_s3_bucket"] == "init-bucket"
    assert data["is_configured"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "malformed_region",
    [
        "invalid_region",
        "us_west_2",
        "US-WEST-2",
        "us-west-",
        "12345",
        "us-",
        "invalid",
        "us-west-2-extra-invalid-",
    ],
)
async def test_put_workspace_config_rejects_malformed_region(
    async_client: AsyncClient, malformed_region: str
):
    """PUT /api/workspace/config rejects malformed region format with 422 Unprocessable Entity."""
    response = await async_client.put(
        "/api/workspace/config",
        json={"aws_region": malformed_region},
    )
    assert response.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "valid_region",
    [
        "us-west-2",
        "us-east-1",
        "us-east-2",
        "eu-west-1",
        "eu-central-1",
        "ap-southeast-1",
        "ap-northeast-1",
        "ca-central-1",
        "sa-east-1",
        "us-gov-west-1",
    ],
)
async def test_put_workspace_config_accepts_valid_regions(
    async_client: AsyncClient, valid_region: str
):
    """PUT /api/workspace/config accepts standard AWS region formats."""
    response = await async_client.put(
        "/api/workspace/config",
        json={"aws_region": valid_region},
    )
    assert response.status_code == 200
    assert response.json()["aws_region"] == valid_region


# ==============================================================================
# GET /api/workspace/connectivity Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_get_workspace_connectivity_shape(async_client: AsyncClient):
    """GET /api/workspace/connectivity returns expected connectivity status response shape."""
    response = await async_client.get("/api/workspace/connectivity")
    assert response.status_code == 200

    data = response.json()
    assert isinstance(data["aws_credentials_valid"], bool)
    assert isinstance(data["region"], str)
    assert isinstance(data["ec2_access"], bool)
    assert isinstance(data["ssm_access"], bool)
    assert isinstance(data["elb_access"], bool)
    assert isinstance(data["rds_access"], bool)
    assert isinstance(data["s3_access"], bool)
    assert isinstance(data["errors"], list)


@pytest.mark.asyncio
async def test_get_workspace_connectivity_mocked_success(async_client: AsyncClient):
    """GET /api/workspace/connectivity reports all services reachable when AWS clients succeed."""
    mock_sts = MagicMock()
    mock_sts.get_caller_identity.return_value = {
        "Account": "123456789012",
        "Arn": "arn:aws:iam::123456789012:user/admin",
    }

    mock_ec2 = MagicMock()
    mock_ec2.describe_instances.return_value = {"Reservations": []}

    mock_ssm = MagicMock()
    mock_ssm.describe_instance_information.return_value = {
        "InstanceInformationList": []
    }

    mock_elbv2 = MagicMock()
    mock_elbv2.describe_load_balancers.return_value = {"LoadBalancers": []}

    mock_rds = MagicMock()
    mock_rds.describe_db_instances.return_value = {"DBInstances": []}

    mock_s3 = MagicMock()
    mock_s3.list_buckets.return_value = {"Buckets": []}

    def mock_client_factory(service_name, region_name=None):
        services = {
            "sts": mock_sts,
            "ec2": mock_ec2,
            "ssm": mock_ssm,
            "elbv2": mock_elbv2,
            "rds": mock_rds,
            "s3": mock_s3,
        }
        return services.get(service_name, MagicMock())

    with patch("boto3.Session") as mock_session_class:
        mock_session_inst = MagicMock()
        mock_session_inst.client.side_effect = mock_client_factory
        mock_session_class.return_value = mock_session_inst

        response = await async_client.get("/api/workspace/connectivity")
        assert response.status_code == 200

        data = response.json()
        assert data["aws_credentials_valid"] is True
        assert data["ec2_access"] is True
        assert data["ssm_access"] is True
        assert data["elb_access"] is True
        assert data["rds_access"] is True
        assert data["s3_access"] is True
        assert data["errors"] == []
        assert data["account_id"] == "123456789012"
        assert data["connected"] is True


@pytest.mark.asyncio
async def test_get_workspace_connectivity_mocked_partial_permission_gap(
    async_client: AsyncClient,
):
    """GET /api/workspace/connectivity handles partial permission gaps gracefully."""
    mock_sts = MagicMock()
    mock_sts.get_caller_identity.return_value = {"Account": "123456789012"}

    mock_ec2 = MagicMock()
    mock_ec2.describe_instances.return_value = {"Reservations": []}

    mock_ssm = MagicMock()
    mock_ssm.describe_instance_information.side_effect = ClientError(
        {"Error": {"Code": "AccessDeniedException", "Message": "Not authorized"}},
        "DescribeInstanceInformation",
    )

    mock_elbv2 = MagicMock()
    mock_elbv2.describe_load_balancers.return_value = {"LoadBalancers": []}

    mock_rds = MagicMock()
    mock_rds.describe_db_instances.side_effect = ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "Access Denied"}},
        "DescribeDBInstances",
    )

    mock_s3 = MagicMock()
    mock_s3.list_buckets.return_value = {"Buckets": []}

    def mock_client_factory(service_name, region_name=None):
        services = {
            "sts": mock_sts,
            "ec2": mock_ec2,
            "ssm": mock_ssm,
            "elbv2": mock_elbv2,
            "rds": mock_rds,
            "s3": mock_s3,
        }
        return services.get(service_name, MagicMock())

    with patch("boto3.Session") as mock_session_class:
        mock_session_inst = MagicMock()
        mock_session_inst.client.side_effect = mock_client_factory
        mock_session_class.return_value = mock_session_inst

        response = await async_client.get("/api/workspace/connectivity")
        assert response.status_code == 200

        data = response.json()
        assert data["aws_credentials_valid"] is True
        assert data["ec2_access"] is True
        assert data["ssm_access"] is False
        assert data["elb_access"] is True
        assert data["rds_access"] is False
        assert data["s3_access"] is True
        assert len(data["errors"]) == 2
        assert any("SSM" in err for err in data["errors"])
        assert any("RDS" in err for err in data["errors"])


@pytest.mark.asyncio
async def test_get_workspace_connectivity_no_credentials(async_client: AsyncClient):
    """GET /api/workspace/connectivity handles missing credentials without crashing."""
    mock_sts = MagicMock()
    mock_sts.get_caller_identity.side_effect = NoCredentialsError()

    with patch("boto3.Session") as mock_session_class:
        mock_session_inst = MagicMock()
        mock_session_inst.client.return_value = mock_sts
        mock_session_class.return_value = mock_session_inst

        response = await async_client.get("/api/workspace/connectivity")
        assert response.status_code == 200

        data = response.json()
        assert data["aws_credentials_valid"] is False
        assert len(data["errors"]) > 0


# ==============================================================================
# Route Alias & Compatibility Tests (/api/v1/workspace)
# ==============================================================================


@pytest.mark.asyncio
async def test_v1_workspace_aliases(async_client: AsyncClient):
    """Verify /api/v1/workspace aliases resolve correctly for frontend compatibility."""
    get_res = await async_client.get("/api/v1/workspace")
    assert get_res.status_code == 200
    assert get_res.json()["aws_region"] == "us-west-2"

    put_res = await async_client.put(
        "/api/v1/workspace",
        json={"aws_region": "eu-central-1", "aws_account_id": "999888777666"},
    )
    assert put_res.status_code == 200
    assert put_res.json()["aws_region"] == "eu-central-1"
    assert put_res.json()["aws_account_id"] == "999888777666"

    conn_res = await async_client.get("/api/v1/workspace/connectivity")
    assert conn_res.status_code == 200
    assert conn_res.json()["region"] == "eu-central-1"
