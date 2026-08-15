"""Unit tests for AWS Application Load Balancer (ALB) discovery service."""

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import pytest
from botocore.exceptions import ClientError
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base
from app.models.alb import ALB, ALBListener, ALBRule, TargetGroup
from app.models.instance import EC2Instance
from app.services.alb_discovery import (
    _call_elbv2_paginated,
    discover_albs,
    extract_certificate_arns,
    parse_default_action,
    resolve_target_ec2_instance,
)


def _make_client_error(code: str, message: str = "Test AWS Error", operation_name: str = "TestOp") -> ClientError:
    """Helper to construct a realistic botocore ClientError."""
    error_response = {
        "Error": {
            "Code": code,
            "Message": message,
        },
        "ResponseMetadata": {
            "HTTPStatusCode": 403 if "AccessDenied" in code or "Unauthorized" in code else 400,
            "RequestId": "fake-request-id-alb-12345",
        },
    }
    return ClientError(error_response=error_response, operation_name=operation_name)


# -----------------------------------------------------------------------------
# Canned ELBv2 JSON Fixtures
# -----------------------------------------------------------------------------

PROD_ALB_ARN = "arn:aws:elasticloadbalancing:us-west-2:123456789012:loadbalancer/app/prod-alb/50dc6c495c0c9188"
DEV_ALB_ARN = "arn:aws:elasticloadbalancing:us-west-2:123456789012:loadbalancer/app/dev-alb/8899aabbccddeeff"

PROD_HTTP_LISTENER_ARN = "arn:aws:elasticloadbalancing:us-west-2:123456789012:listener/app/prod-alb/50dc6c495c0c9188/http80"
PROD_HTTPS_LISTENER_ARN = "arn:aws:elasticloadbalancing:us-west-2:123456789012:listener/app/prod-alb/50dc6c495c0c9188/https443"
DEV_HTTP_LISTENER_ARN = "arn:aws:elasticloadbalancing:us-west-2:123456789012:listener/app/dev-alb/8899aabbccddeeff/http80"

CERT_DEFAULT_ARN = "arn:aws:acm:us-west-2:123456789012:certificate/11111111-2222-3333-4444-555555555555"
CERT_SNI_1_ARN = "arn:aws:acm:us-west-2:123456789012:certificate/66666666-7777-8888-9999-000000000000"

RULE_PROD_10_ARN = "arn:aws:elasticloadbalancing:us-west-2:123456789012:listener-rule/app/prod-alb/50dc6c495c0c9188/https443/rule10"
RULE_PROD_DEFAULT_ARN = "arn:aws:elasticloadbalancing:us-west-2:123456789012:listener-rule/app/prod-alb/50dc6c495c0c9188/https443/default"

TG_PROD_ARN = "arn:aws:elasticloadbalancing:us-west-2:123456789012:targetgroup/tg-wp-prod/73e2d6bc24d8a067"
TG_DEV_ARN = "arn:aws:elasticloadbalancing:us-west-2:123456789012:targetgroup/tg-wp-dev/1234567890abcdef"

MOCK_DESCRIBE_LOAD_BALANCERS_RESPONSE = {
    "LoadBalancers": [
        {
            "LoadBalancerArn": PROD_ALB_ARN,
            "DNSName": "prod-alb-1234567890.us-west-2.elb.amazonaws.com",
            "CanonicalHostedZoneId": "Z2PCDIPNDIKSM4",
            "CreatedTime": datetime(2026, 1, 15, 10, 0, 0, tzinfo=timezone.utc),
            "LoadBalancerName": "prod-alb",
            "Scheme": "internet-facing",
            "VpcId": "vpc-0123456789abcdef0",
            "State": {
                "Code": "active",
            },
            "Type": "application",
            "IpAddressType": "ipv4",
        },
        {
            "LoadBalancerArn": DEV_ALB_ARN,
            "DNSName": "dev-alb-9876543210.us-west-2.elb.amazonaws.com",
            "CanonicalHostedZoneId": "Z2PCDIPNDIKSM4",
            "CreatedTime": datetime(2026, 1, 20, 12, 0, 0, tzinfo=timezone.utc),
            "LoadBalancerName": "dev-alb",
            "Scheme": "internal",
            "VpcId": "vpc-0123456789abcdef0",
            "State": {
                "Code": "active",
            },
            "Type": "application",
            "IpAddressType": "ipv4",
        },
    ]
}

MOCK_PROD_LISTENERS_RESPONSE = {
    "Listeners": [
        {
            "ListenerArn": PROD_HTTP_LISTENER_ARN,
            "LoadBalancerArn": PROD_ALB_ARN,
            "Port": 80,
            "Protocol": "HTTP",
            "DefaultActions": [
                {
                    "Type": "redirect",
                    "Order": 1,
                    "RedirectConfig": {
                        "Protocol": "HTTPS",
                        "Port": "443",
                        "StatusCode": "HTTP_301",
                    },
                }
            ],
        },
        {
            "ListenerArn": PROD_HTTPS_LISTENER_ARN,
            "LoadBalancerArn": PROD_ALB_ARN,
            "Port": 443,
            "Protocol": "HTTPS",
            "SslPolicy": "ELBSecurityPolicy-TLS13-1-2-2021-06",
            "Certificates": [
                {
                    "CertificateArn": CERT_DEFAULT_ARN,
                    "IsDefault": True,
                }
            ],
            "DefaultActions": [
                {
                    "Type": "forward",
                    "TargetGroupArn": TG_PROD_ARN,
                    "Order": 1,
                }
            ],
        },
    ]
}

MOCK_DEV_LISTENERS_RESPONSE = {
    "Listeners": [
        {
            "ListenerArn": DEV_HTTP_LISTENER_ARN,
            "LoadBalancerArn": DEV_ALB_ARN,
            "Port": 80,
            "Protocol": "HTTP",
            "DefaultActions": [
                {
                    "Type": "forward",
                    "TargetGroupArn": TG_DEV_ARN,
                    "Order": 1,
                }
            ],
        }
    ]
}

MOCK_LISTENER_CERTIFICATES_RESPONSE = {
    "Certificates": [
        {
            "CertificateArn": CERT_DEFAULT_ARN,
            "IsDefault": True,
        },
        {
            "CertificateArn": CERT_SNI_1_ARN,
            "IsDefault": False,
        },
    ]
}

MOCK_PROD_HTTPS_RULES_RESPONSE = {
    "Rules": [
        {
            "RuleArn": RULE_PROD_10_ARN,
            "Priority": "10",
            "Conditions": [
                {
                    "Field": "host-header",
                    "Values": ["cfs10.ucsd.edu", "cfs10-prod.ucsd.edu"],
                    "HostHeaderConfig": {
                        "Values": ["cfs10.ucsd.edu", "cfs10-prod.ucsd.edu"],
                    },
                },
                {
                    "Field": "path-pattern",
                    "Values": ["/wp-*"],
                    "PathPatternConfig": {
                        "Values": ["/wp-*"],
                    },
                },
            ],
            "Actions": [
                {
                    "Type": "forward",
                    "TargetGroupArn": TG_PROD_ARN,
                    "Order": 1,
                }
            ],
            "IsDefault": False,
        },
        {
            "RuleArn": RULE_PROD_DEFAULT_ARN,
            "Priority": "default",
            "Conditions": [],
            "Actions": [
                {
                    "Type": "fixed-response",
                    "Order": 1,
                    "FixedResponseConfig": {
                        "StatusCode": "404",
                        "ContentType": "text/plain",
                        "MessageBody": "Not Found",
                    },
                }
            ],
            "IsDefault": True,
        },
    ]
}

MOCK_TARGET_GROUPS_RESPONSE = {
    "TargetGroups": [
        {
            "TargetGroupArn": TG_PROD_ARN,
            "TargetGroupName": "tg-wp-prod",
            "Protocol": "HTTP",
            "Port": 80,
            "VpcId": "vpc-0123456789abcdef0",
            "TargetType": "instance",
            "HealthCheckPath": "/healthz",
            "HealthCheckProtocol": "HTTP",
            "HealthCheckPort": "traffic-port",
            "HealthCheckEnabled": True,
        },
        {
            "TargetGroupArn": TG_DEV_ARN,
            "TargetGroupName": "tg-wp-dev",
            "Protocol": "HTTP",
            "Port": 80,
            "VpcId": "vpc-0123456789abcdef0",
            "TargetType": "instance",
            "HealthCheckPath": "/wp-login.php",
            "HealthCheckProtocol": "HTTP",
            "HealthCheckPort": "traffic-port",
            "HealthCheckEnabled": True,
        },
    ]
}

MOCK_PROD_TARGET_HEALTH_RESPONSE = {
    "TargetHealthDescriptions": [
        {
            "Target": {
                "Id": "i-0123456789abcdef0",
                "Port": 80,
                "AvailabilityZone": "us-west-2a",
            },
            "HealthCheckPort": "80",
            "TargetHealth": {
                "State": "healthy",
                "Reason": None,
                "Description": None,
            },
        },
        {
            "Target": {
                "Id": "i-0987654321fedcba0",
                "Port": 80,
                "AvailabilityZone": "us-west-2b",
            },
            "HealthCheckPort": "80",
            "TargetHealth": {
                "State": "unhealthy",
                "Reason": "Target.ResponseCodeMismatch",
                "Description": "Health checks failed with these codes: [500]",
            },
        },
    ]
}

MOCK_DEV_TARGET_HEALTH_RESPONSE = {
    "TargetHealthDescriptions": [
        {
            "Target": {
                "Id": "i-11223344556677889",
                "Port": 80,
                "AvailabilityZone": "us-west-2a",
            },
            "HealthCheckPort": "80",
            "TargetHealth": {
                "State": "healthy",
                "Reason": None,
                "Description": None,
            },
        }
    ]
}


class MockELBv2Client:
    """Mock boto3 ELBv2 client implementing canned responses."""

    def __init__(self):
        self.load_balancers_response = MOCK_DESCRIBE_LOAD_BALANCERS_RESPONSE
        self.listeners_by_alb = {
            PROD_ALB_ARN: MOCK_PROD_LISTENERS_RESPONSE,
            DEV_ALB_ARN: MOCK_DEV_LISTENERS_RESPONSE,
        }
        self.certificates_by_listener = {
            PROD_HTTPS_LISTENER_ARN: MOCK_LISTENER_CERTIFICATES_RESPONSE,
            PROD_HTTP_LISTENER_ARN: {"Certificates": []},
            DEV_HTTP_LISTENER_ARN: {"Certificates": []},
        }
        self.rules_by_listener = {
            PROD_HTTPS_LISTENER_ARN: MOCK_PROD_HTTPS_RULES_RESPONSE,
            PROD_HTTP_LISTENER_ARN: {"Rules": []},
            DEV_HTTP_LISTENER_ARN: {"Rules": []},
        }
        self.target_groups_response = MOCK_TARGET_GROUPS_RESPONSE
        self.target_health_by_tg = {
            TG_PROD_ARN: MOCK_PROD_TARGET_HEALTH_RESPONSE,
            TG_DEV_ARN: MOCK_DEV_TARGET_HEALTH_RESPONSE,
        }

    def describe_load_balancers(self, **kwargs):
        return self.load_balancers_response

    def describe_listeners(self, LoadBalancerArn=None, **kwargs):
        return self.listeners_by_alb.get(LoadBalancerArn, {"Listeners": []})

    def describe_listener_certificates(self, ListenerArn=None, **kwargs):
        return self.certificates_by_listener.get(ListenerArn, {"Certificates": []})

    def describe_rules(self, ListenerArn=None, **kwargs):
        return self.rules_by_listener.get(ListenerArn, {"Rules": []})

    def describe_target_groups(self, **kwargs):
        return self.target_groups_response

    def describe_target_health(self, TargetGroupArn=None, **kwargs):
        return self.target_health_by_tg.get(TargetGroupArn, {"TargetHealthDescriptions": []})


# -----------------------------------------------------------------------------
# Pytest Fixtures
# -----------------------------------------------------------------------------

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


@pytest.fixture
async def seeded_ec2_instances(db_session: AsyncSession):
    """Seed test EC2 instances into the database for target resolution."""
    ec2_1 = EC2Instance(
        instance_id="i-0123456789abcdef0",
        hostname="wp-prod-node-1.internal",
        private_ip="10.0.1.100",
        public_ip="54.214.10.100",
        vpc_id="vpc-0123456789abcdef0",
        subnet_id="subnet-01234567",
        instance_type="t3.medium",
        state="running",
        intended_role="prod",
        placement_type="shared",
        operator_confirmed=True,
        ssm_status="online",
    )
    ec2_2 = EC2Instance(
        instance_id="i-0987654321fedcba0",
        hostname="wp-prod-node-2.internal",
        private_ip="10.0.1.101",
        public_ip="54.214.10.101",
        vpc_id="vpc-0123456789abcdef0",
        subnet_id="subnet-01234567",
        instance_type="t3.medium",
        state="running",
        intended_role="prod",
        placement_type="shared",
        operator_confirmed=True,
        ssm_status="online",
    )
    ec2_3 = EC2Instance(
        instance_id="i-11223344556677889",
        hostname="wp-dev-node-1.internal",
        private_ip="10.0.2.100",
        public_ip="54.214.20.100",
        vpc_id="vpc-0123456789abcdef0",
        subnet_id="subnet-89abcdef",
        instance_type="t3.small",
        state="running",
        intended_role="dev",
        placement_type="shared",
        operator_confirmed=True,
        ssm_status="online",
    )
    db_session.add_all([ec2_1, ec2_2, ec2_3])
    await db_session.flush()
    return [ec2_1, ec2_2, ec2_3]


# -----------------------------------------------------------------------------
# Unit Tests
# -----------------------------------------------------------------------------

async def test_full_alb_discovery_with_fixtures(
    db_session: AsyncSession,
    seeded_ec2_instances: List[EC2Instance],
):
    """Verify full discovery of ALBs, listeners, certificates, rules, target groups, and target health."""
    mock_client = MockELBv2Client()

    result = await discover_albs(mock_client, db_session)

    # 1. Check stats and returned entities
    assert result["stats"]["albs_count"] == 2
    assert result["stats"]["listeners_count"] == 3
    assert result["stats"]["rules_count"] == 2
    assert result["stats"]["target_groups_count"] == 2
    assert result["stats"]["unhealthy_targets_count"] == 1
    assert len(result["permission_gaps"]) == 0

    # 2. Check ALB records in DB
    stmt_albs = select(ALB).order_by(ALB.name)
    albs = (await db_session.execute(stmt_albs)).scalars().all()
    assert len(albs) == 2

    dev_alb, prod_alb = albs[0], albs[1]
    assert dev_alb.name == "dev-alb"
    assert dev_alb.arn == DEV_ALB_ARN
    assert dev_alb.scheme == "internal"
    assert dev_alb.alb_type == "application"
    assert dev_alb.state == "active"

    assert prod_alb.name == "prod-alb"
    assert prod_alb.arn == PROD_ALB_ARN
    assert prod_alb.dns_name == "prod-alb-1234567890.us-west-2.elb.amazonaws.com"
    assert prod_alb.scheme == "internet-facing"
    assert prod_alb.vpc_id == "vpc-0123456789abcdef0"
    assert prod_alb.state == "active"

    # 3. Check Listener parsing & certificates
    stmt_listeners = select(ALBListener).order_by(ALBListener.port, ALBListener.protocol)
    listeners = (await db_session.execute(stmt_listeners)).scalars().all()
    assert len(listeners) == 3

    # Prod HTTPS Listener (Port 443)
    https_listener = next(l for l in listeners if l.arn == PROD_HTTPS_LISTENER_ARN)
    assert https_listener.alb_id == prod_alb.id
    assert https_listener.port == 443
    assert https_listener.protocol == "HTTPS"
    assert https_listener.ssl_policy == "ELBSecurityPolicy-TLS13-1-2-2021-06"
    assert https_listener.default_action_type == "forward"
    assert https_listener.target_group_arn == TG_PROD_ARN

    # Certificates JSON matches default + SNI certs
    cert_arns = json.loads(https_listener.certificate_arns_json)
    assert CERT_DEFAULT_ARN in cert_arns
    assert CERT_SNI_1_ARN in cert_arns
    assert len(cert_arns) == 2

    # Prod HTTP Listener (Port 80)
    http_listener = next(l for l in listeners if l.arn == PROD_HTTP_LISTENER_ARN)
    assert http_listener.alb_id == prod_alb.id
    assert http_listener.port == 80
    assert http_listener.protocol == "HTTP"
    assert http_listener.default_action_type == "redirect"

    # 4. Check Rule parsing & conditions / actions
    stmt_rules = select(ALBRule).where(ALBRule.listener_id == https_listener.id).order_by(ALBRule.priority)
    rules = (await db_session.execute(stmt_rules)).scalars().all()
    assert len(rules) == 2

    rule_10 = next(r for r in rules if r.priority == "10")
    assert rule_10.arn == RULE_PROD_10_ARN
    conditions = json.loads(rule_10.conditions_json)
    assert len(conditions) == 2
    assert conditions[0]["Field"] == "host-header"
    assert "cfs10.ucsd.edu" in conditions[0]["Values"]
    assert conditions[1]["Field"] == "path-pattern"
    assert "/wp-*" in conditions[1]["Values"]

    actions = json.loads(rule_10.actions_json)
    assert len(actions) == 1
    assert actions[0]["Type"] == "forward"
    assert actions[0]["TargetGroupArn"] == TG_PROD_ARN

    rule_default = next(r for r in rules if r.priority == "default")
    assert rule_default.arn == RULE_PROD_DEFAULT_ARN
    actions_def = json.loads(rule_default.actions_json)
    assert actions_def[0]["Type"] == "fixed-response"
    assert actions_def[0]["FixedResponseConfig"]["StatusCode"] == "404"

    # 5. Check Target Group parsing
    stmt_tgs = select(TargetGroup).order_by(TargetGroup.name)
    tgs = (await db_session.execute(stmt_tgs)).scalars().all()
    assert len(tgs) == 2

    tg_prod = next(t for t in tgs if t.arn == TG_PROD_ARN)
    assert tg_prod.name == "tg-wp-prod"
    assert tg_prod.protocol == "HTTP"
    assert tg_prod.port == 80
    assert tg_prod.vpc_id == "vpc-0123456789abcdef0"
    assert tg_prod.target_type == "instance"
    assert tg_prod.health_check_path == "/healthz"

    # 6. Check Target Group's registered instance resolution to EC2Instance rows
    targets = json.loads(tg_prod.targets_json)
    assert len(targets) == 2

    # Target 1: Healthy instance
    target1 = next(t for t in targets if t["id"] == "i-0123456789abcdef0")
    assert target1["state"] == "healthy"
    assert target1["reason"] is None
    assert target1["description"] is None
    assert target1["port"] == 80
    assert target1["availability_zone"] == "us-west-2a"
    assert target1["ec2_instance_id"] == "i-0123456789abcdef0"
    assert target1["ec2_db_id"] == seeded_ec2_instances[0].id
    assert target1["ec2_hostname"] == "wp-prod-node-1.internal"
    assert target1["ec2_private_ip"] == "10.0.1.100"

    # Target 2: Unhealthy instance captured with reason & description
    target2 = next(t for t in targets if t["id"] == "i-0987654321fedcba0")
    assert target2["state"] == "unhealthy"
    assert target2["reason"] == "Target.ResponseCodeMismatch"
    assert target2["description"] == "Health checks failed with these codes: [500]"
    assert target2["ec2_instance_id"] == "i-0987654321fedcba0"
    assert target2["ec2_db_id"] == seeded_ec2_instances[1].id
    assert target2["ec2_hostname"] == "wp-prod-node-2.internal"
    assert target2["ec2_private_ip"] == "10.0.1.101"

    # Dev Target Group
    tg_dev = next(t for t in tgs if t.arn == TG_DEV_ARN)
    dev_targets = json.loads(tg_dev.targets_json)
    assert len(dev_targets) == 1
    assert dev_targets[0]["id"] == "i-11223344556677889"
    assert dev_targets[0]["state"] == "healthy"
    assert dev_targets[0]["ec2_db_id"] == seeded_ec2_instances[2].id


async def test_unhealthy_target_captured_with_various_reasons(db_session: AsyncSession):
    """Verify various unhealthy reasons and descriptions are accurately captured."""
    client = MockELBv2Client()
    client.load_balancers_response = {"LoadBalancers": []}
    client.target_groups_response = {
        "TargetGroups": [
            {
                "TargetGroupArn": "arn:aws:elasticloadbalancing:us-west-2:123456789012:targetgroup/tg-test/111",
                "TargetGroupName": "tg-test",
                "Protocol": "HTTP",
                "Port": 80,
                "TargetType": "instance",
                "HealthCheckPath": "/status",
            }
        ]
    }
    client.target_health_by_tg = {
        "arn:aws:elasticloadbalancing:us-west-2:123456789012:targetgroup/tg-test/111": {
            "TargetHealthDescriptions": [
                {
                    "Target": {"Id": "i-timeout1", "Port": 80},
                    "TargetHealth": {
                        "State": "unhealthy",
                        "Reason": "Target.Timeout",
                        "Description": "Connection timed out after 5000 milliseconds",
                    },
                },
                {
                    "Target": {"Id": "i-failedhc", "Port": 80},
                    "TargetHealth": {
                        "State": "unhealthy",
                        "Reason": "Target.FailedHealthChecks",
                        "Description": "Health checks failed",
                    },
                },
                {
                    "Target": {"Id": "i-draining1", "Port": 80},
                    "TargetHealth": {
                        "State": "draining",
                        "Reason": "Target.DeregistrationInProgress",
                        "Description": "Target is in the process of deregistration",
                    },
                },
            ]
        }
    }

    result = await discover_albs(client, db_session)

    assert result["stats"]["target_groups_count"] == 1
    assert result["stats"]["unhealthy_targets_count"] == 2

    stmt = select(TargetGroup).where(TargetGroup.name == "tg-test")
    tg = (await db_session.execute(stmt)).scalar_one()
    targets = json.loads(tg.targets_json)
    assert len(targets) == 3

    t_timeout = next(t for t in targets if t["id"] == "i-timeout1")
    assert t_timeout["state"] == "unhealthy"
    assert t_timeout["reason"] == "Target.Timeout"
    assert t_timeout["description"] == "Connection timed out after 5000 milliseconds"

    t_failed = next(t for t in targets if t["id"] == "i-failedhc")
    assert t_failed["state"] == "unhealthy"
    assert t_failed["reason"] == "Target.FailedHealthChecks"
    assert t_failed["description"] == "Health checks failed"

    t_draining = next(t for t in targets if t["id"] == "i-draining1")
    assert t_draining["state"] == "draining"
    assert t_draining["reason"] == "Target.DeregistrationInProgress"


async def test_target_group_resolves_instance_by_private_ip(db_session: AsyncSession):
    """Verify IP target resolution resolves to EC2Instance by private_ip."""
    ec2 = EC2Instance(
        instance_id="i-iptargettest",
        hostname="wp-ip-node.internal",
        private_ip="10.0.5.25",
        public_ip="54.214.50.25",
        vpc_id="vpc-111",
        state="running",
    )
    db_session.add(ec2)
    await db_session.flush()

    client = MockELBv2Client()
    client.load_balancers_response = {"LoadBalancers": []}
    client.target_groups_response = {
        "TargetGroups": [
            {
                "TargetGroupArn": "arn:aws:elasticloadbalancing:us-west-2:123456789012:targetgroup/tg-ip/222",
                "TargetGroupName": "tg-ip",
                "Protocol": "HTTP",
                "Port": 80,
                "TargetType": "ip",
            }
        ]
    }
    client.target_health_by_tg = {
        "arn:aws:elasticloadbalancing:us-west-2:123456789012:targetgroup/tg-ip/222": {
            "TargetHealthDescriptions": [
                {
                    "Target": {"Id": "10.0.5.25", "Port": 80},
                    "TargetHealth": {"State": "healthy"},
                }
            ]
        }
    }

    result = await discover_albs(client, db_session)
    assert result["stats"]["target_groups_count"] == 1

    stmt = select(TargetGroup).where(TargetGroup.name == "tg-ip")
    tg = (await db_session.execute(stmt)).scalar_one()
    targets = json.loads(tg.targets_json)
    assert len(targets) == 1
    assert targets[0]["id"] == "10.0.5.25"
    assert targets[0]["ec2_instance_id"] == "i-iptargettest"
    assert targets[0]["ec2_db_id"] == ec2.id
    assert targets[0]["ec2_hostname"] == "wp-ip-node.internal"


async def test_target_group_handles_unregistered_target(db_session: AsyncSession):
    """Verify target group gracefully records targets that do not match any known EC2Instance."""
    client = MockELBv2Client()
    client.load_balancers_response = {"LoadBalancers": []}
    client.target_groups_response = {
        "TargetGroups": [
            {
                "TargetGroupArn": "arn:aws:elasticloadbalancing:us-west-2:123456789012:targetgroup/tg-unknown/333",
                "TargetGroupName": "tg-unknown",
                "Protocol": "HTTP",
                "Port": 80,
                "TargetType": "instance",
            }
        ]
    }
    client.target_health_by_tg = {
        "arn:aws:elasticloadbalancing:us-west-2:123456789012:targetgroup/tg-unknown/333": {
            "TargetHealthDescriptions": [
                {
                    "Target": {"Id": "i-unknown9999", "Port": 8080},
                    "TargetHealth": {"State": "healthy"},
                }
            ]
        }
    }

    result = await discover_albs(client, db_session)
    stmt = select(TargetGroup).where(TargetGroup.name == "tg-unknown")
    tg = (await db_session.execute(stmt)).scalar_one()
    targets = json.loads(tg.targets_json)
    assert len(targets) == 1
    assert targets[0]["id"] == "i-unknown9999"
    assert targets[0]["ec2_instance_id"] is None
    assert targets[0]["ec2_db_id"] is None


async def test_discovery_idempotent_and_updates_existing_records(
    db_session: AsyncSession,
    seeded_ec2_instances: List[EC2Instance],
):
    """Verify that multiple discovery runs update existing records in-place without creating duplicates."""
    client = MockELBv2Client()

    # First run
    res1 = await discover_albs(client, db_session)
    assert res1["stats"]["albs_count"] == 2
    assert res1["stats"]["target_groups_count"] == 2

    # Verify initial count
    count_albs_1 = len((await db_session.execute(select(ALB))).scalars().all())
    count_listeners_1 = len((await db_session.execute(select(ALBListener))).scalars().all())
    count_rules_1 = len((await db_session.execute(select(ALBRule))).scalars().all())
    count_tgs_1 = len((await db_session.execute(select(TargetGroup))).scalars().all())

    assert count_albs_1 == 2
    assert count_listeners_1 == 3
    assert count_rules_1 == 2
    assert count_tgs_1 == 2

    # Mutate mock response for second run (update state and target health)
    client.load_balancers_response = {
        "LoadBalancers": [
            {
                "LoadBalancerArn": PROD_ALB_ARN,
                "DNSName": "prod-alb-updated.us-west-2.elb.amazonaws.com",
                "LoadBalancerName": "prod-alb-renamed",
                "Scheme": "internet-facing",
                "VpcId": "vpc-0123456789abcdef0",
                "State": {"Code": "provisioning"},
                "Type": "application",
            }
        ]
    }
    client.target_health_by_tg = {
        TG_PROD_ARN: {
            "TargetHealthDescriptions": [
                {
                    "Target": {"Id": "i-0123456789abcdef0", "Port": 80},
                    "TargetHealth": {
                        "State": "unhealthy",
                        "Reason": "Target.Timeout",
                        "Description": "Timeout connecting to target",
                    },
                }
            ]
        }
    }

    # Second run
    res2 = await discover_albs(client, db_session)
    assert res2["stats"]["albs_count"] == 1

    # Verify updated fields on prod-alb
    stmt = select(ALB).where(ALB.arn == PROD_ALB_ARN)
    updated_alb = (await db_session.execute(stmt)).scalar_one()
    assert updated_alb.name == "prod-alb-renamed"
    assert updated_alb.dns_name == "prod-alb-updated.us-west-2.elb.amazonaws.com"
    assert updated_alb.state == "provisioning"

    # Verify updated target health on prod target group
    stmt_tg = select(TargetGroup).where(TargetGroup.arn == TG_PROD_ARN)
    updated_tg = (await db_session.execute(stmt_tg)).scalar_one()
    updated_targets = json.loads(updated_tg.targets_json)
    assert len(updated_targets) == 1
    assert updated_targets[0]["state"] == "unhealthy"
    assert updated_targets[0]["reason"] == "Target.Timeout"


async def test_permission_gap_handling_on_listener_certificates(db_session: AsyncSession):
    """Verify discovery continues gracefully if describe_listener_certificates returns AccessDenied."""
    client = MockELBv2Client()

    def _mock_describe_certs_error(**kwargs):
        raise _make_client_error("AccessDenied", "User is not authorized to perform describe_listener_certificates")

    client.describe_listener_certificates = _mock_describe_certs_error

    result = await discover_albs(client, db_session)

    # Should still discover the ALBs and listeners using inline certs
    assert result["stats"]["albs_count"] == 2
    assert result["stats"]["listeners_count"] == 3
    assert len(result["permission_gaps"]) >= 1

    # HTTPS listener should still have inline default certificate
    stmt = select(ALBListener).where(ALBListener.arn == PROD_HTTPS_LISTENER_ARN)
    listener = (await db_session.execute(stmt)).scalar_one()
    cert_arns = json.loads(listener.certificate_arns_json)
    assert CERT_DEFAULT_ARN in cert_arns


async def test_permission_gap_handling_on_target_health(db_session: AsyncSession):
    """Verify discovery continues gracefully if describe_target_health returns UnauthorizedOperation."""
    client = MockELBv2Client()

    def _mock_describe_health_error(**kwargs):
        raise _make_client_error("UnauthorizedOperation", "You are not authorized to perform this operation.")

    client.describe_target_health = _mock_describe_health_error

    result = await discover_albs(client, db_session)

    # Should still discover target groups even if health check is denied
    assert result["stats"]["target_groups_count"] == 2
    assert len(result["permission_gaps"]) >= 1

    stmt = select(TargetGroup).where(TargetGroup.arn == TG_PROD_ARN)
    tg = (await db_session.execute(stmt)).scalar_one()
    assert tg.name == "tg-wp-prod"
    assert tg.targets_json is None


async def test_empty_aws_account(db_session: AsyncSession):
    """Verify discover_albs works cleanly when AWS returns empty lists."""
    client = MockELBv2Client()
    client.load_balancers_response = {"LoadBalancers": []}
    client.target_groups_response = {"TargetGroups": []}

    result = await discover_albs(client, db_session)

    assert result["stats"]["albs_count"] == 0
    assert result["stats"]["listeners_count"] == 0
    assert result["stats"]["rules_count"] == 0
    assert result["stats"]["target_groups_count"] == 0
    assert result["stats"]["unhealthy_targets_count"] == 0
    assert len(result["permission_gaps"]) == 0


async def test_db_session_required():
    """Verify discover_albs raises ValueError if db_session is None."""
    client = MockELBv2Client()
    with pytest.raises(ValueError, match="db_session is required"):
        await discover_albs(client, db_session=None)


def test_parse_default_action_helper():
    """Test parse_default_action helper with various action configurations."""
    # 1. Empty / None
    assert parse_default_action(None) == ("forward", None)
    assert parse_default_action([]) == ("forward", None)

    # 2. Simple direct TargetGroupArn
    action_1 = [{"Type": "forward", "TargetGroupArn": "arn:aws:tg-1"}]
    assert parse_default_action(action_1) == ("forward", "arn:aws:tg-1")

    # 3. ForwardConfig with target groups
    action_2 = [
        {
            "Type": "forward",
            "ForwardConfig": {
                "TargetGroups": [{"TargetGroupArn": "arn:aws:tg-2", "Weight": 1}]
            },
        }
    ]
    assert parse_default_action(action_2) == ("forward", "arn:aws:tg-2")

    # 4. Redirect
    action_3 = [{"Type": "redirect", "RedirectConfig": {"StatusCode": "HTTP_301"}}]
    assert parse_default_action(action_3) == ("redirect", None)


def test_extract_certificate_arns_deduplication():
    """Test extract_certificate_arns helper deduplication and inline merging."""
    inline_certs = [
        {"CertificateArn": "arn:aws:cert-1"},
        {"CertificateArn": "arn:aws:cert-2"},
    ]

    class CertMockClient:
        def describe_listener_certificates(self, **kwargs):
            return {
                "Certificates": [
                    {"CertificateArn": "arn:aws:cert-2"},  # duplicate
                    {"CertificateArn": "arn:aws:cert-3"},  # new
                ]
            }

    certs, gaps = extract_certificate_arns(CertMockClient(), "arn:aws:listener", inline_certs)
    assert certs == ["arn:aws:cert-1", "arn:aws:cert-2", "arn:aws:cert-3"]
    assert len(gaps) == 0


async def test_resolve_target_ec2_instance_helper(db_session: AsyncSession):
    """Direct unit test of resolve_target_ec2_instance helper."""
    # Empty query
    assert await resolve_target_ec2_instance(None, db_session) is None
    assert await resolve_target_ec2_instance("", db_session) is None

    # Not found
    assert await resolve_target_ec2_instance("i-nonexistent", db_session) is None

    # Seed an instance
    ec2 = EC2Instance(
        instance_id="i-resolvehelper123",
        hostname="wp-resolve.internal",
        private_ip="10.0.99.10",
        public_ip="54.214.99.10",
        vpc_id="vpc-999",
    )
    db_session.add(ec2)
    await db_session.flush()

    # Found by instance_id
    found_by_id = await resolve_target_ec2_instance("i-resolvehelper123", db_session)
    assert found_by_id is not None
    assert found_by_id.id == ec2.id
    assert found_by_id.hostname == "wp-resolve.internal"

    # Found by private_ip
    found_by_ip = await resolve_target_ec2_instance("10.0.99.10", db_session)
    assert found_by_ip is not None
    assert found_by_ip.id == ec2.id

    # Found by public_ip
    found_by_pub_ip = await resolve_target_ec2_instance("54.214.99.10", db_session)
    assert found_by_pub_ip is not None
    assert found_by_pub_ip.id == ec2.id


def test_pagination_helper_with_markers():
    """Verify _call_elbv2_paginated follows NextMarker correctly."""
    call_count = 0

    class PagedMockClient:
        def describe_load_balancers(self, Marker=None, **kwargs):
            nonlocal call_count
            call_count += 1
            if Marker is None:
                return {
                    "LoadBalancers": [{"LoadBalancerArn": "arn:1"}, {"LoadBalancerArn": "arn:2"}],
                    "NextMarker": "page2marker",
                }
            elif Marker == "page2marker":
                return {
                    "LoadBalancers": [{"LoadBalancerArn": "arn:3"}],
                    "NextMarker": None,
                }
            return {"LoadBalancers": []}

    client = PagedMockClient()
    items, gaps = _call_elbv2_paginated(client, "describe_load_balancers", "LoadBalancers")
    assert len(items) == 3
    assert [i["LoadBalancerArn"] for i in items] == ["arn:1", "arn:2", "arn:3"]
    assert call_count == 2
    assert len(gaps) == 0


async def test_alb_and_target_group_staleness_lifecycle(
    db_session: AsyncSession,
    seeded_ec2_instances: List[EC2Instance],
):
    """Verify absent ALBs, listeners, and target groups are marked 'absent', flip back to 'present' upon reappearance, and permission gaps preserve state."""
    client = MockELBv2Client()

    # --- Run 1: Full discovery of all resources ---
    res1 = await discover_albs(client, db_session)
    assert res1["stats"]["albs_count"] == 2
    assert res1["stats"]["target_groups_count"] == 2

    # Query initial records and record IDs and last_seen_at
    stmt_albs = select(ALB).order_by(ALB.name)
    albs_run1 = (await db_session.execute(stmt_albs)).scalars().all()
    assert len(albs_run1) == 2
    dev_alb, prod_alb = albs_run1[0], albs_run1[1]
    dev_alb_id = dev_alb.id
    prod_alb_id = prod_alb.id
    assert dev_alb.inventory_state == "present"
    assert dev_alb.last_seen_at is not None
    assert prod_alb.inventory_state == "present"
    assert prod_alb.last_seen_at is not None
    dev_alb_last_seen_1 = dev_alb.last_seen_at

    stmt_tgs = select(TargetGroup).order_by(TargetGroup.name)
    tgs_run1 = (await db_session.execute(stmt_tgs)).scalars().all()
    tg_dev, tg_prod = tgs_run1[0], tgs_run1[1]
    tg_dev_id = tg_dev.id
    tg_prod_id = tg_prod.id
    assert tg_dev.inventory_state == "present"
    assert tg_prod.inventory_state == "present"
    tg_dev_last_seen_1 = tg_dev.last_seen_at

    stmt_listeners = select(ALBListener).where(ALBListener.alb_id == dev_alb_id)
    dev_listeners_1 = (await db_session.execute(stmt_listeners)).scalars().all()
    assert len(dev_listeners_1) == 1
    dev_listener_id = dev_listeners_1[0].id
    assert dev_listeners_1[0].inventory_state == "present"

    # --- Run 2: dev-alb and dev-tg are removed from AWS (only prod returned) ---
    client.load_balancers_response = {
        "LoadBalancers": [MOCK_DESCRIBE_LOAD_BALANCERS_RESPONSE["LoadBalancers"][0]]  # Only prod-alb
    }
    client.target_groups_response = {
        "TargetGroups": [MOCK_TARGET_GROUPS_RESPONSE["TargetGroups"][0]]  # Only tg-wp-prod
    }

    res2 = await discover_albs(client, db_session)
    assert res2["stats"]["albs_count"] == 1
    assert res2["stats"]["target_groups_count"] == 1

    # In DB, ALL resources must still exist with SAME primary keys
    albs_run2 = (await db_session.execute(stmt_albs)).scalars().all()
    assert len(albs_run2) == 2
    dev_alb_2, prod_alb_2 = albs_run2[0], albs_run2[1]
    assert dev_alb_2.id == dev_alb_id
    assert dev_alb_2.inventory_state == "absent"
    assert dev_alb_2.last_seen_at == dev_alb_last_seen_1  # Preserves last valid seen timestamp

    assert prod_alb_2.id == prod_alb_id
    assert prod_alb_2.inventory_state == "present"

    tgs_run2 = (await db_session.execute(stmt_tgs)).scalars().all()
    assert len(tgs_run2) == 2
    tg_dev_2, tg_prod_2 = tgs_run2[0], tgs_run2[1]
    assert tg_dev_2.id == tg_dev_id
    assert tg_dev_2.inventory_state == "absent"
    assert tg_prod_2.id == tg_prod_id
    assert tg_prod_2.inventory_state == "present"

    dev_listeners_2 = (await db_session.execute(stmt_listeners)).scalars().all()
    assert len(dev_listeners_2) == 1
    assert dev_listeners_2[0].id == dev_listener_id
    assert dev_listeners_2[0].inventory_state == "absent"

    # --- Run 3: Permission gap run (AccessDenied on describe_load_balancers and describe_target_groups) ---
    def _mock_error_lb(**kwargs):
        raise _make_client_error("AccessDenied", "User not authorized to perform describe_load_balancers")

    def _mock_error_tg(**kwargs):
        raise _make_client_error("AccessDenied", "User not authorized to perform describe_target_groups")

    client.describe_load_balancers = _mock_error_lb
    client.describe_target_groups = _mock_error_tg

    res3 = await discover_albs(client, db_session)
    assert len(res3["permission_gaps"]) >= 1

    # DB state must remain completely UNTOUCHED (PRD §11 guard: no soft erase)
    albs_run3 = (await db_session.execute(stmt_albs)).scalars().all()
    assert albs_run3[0].inventory_state == "absent"
    assert albs_run3[1].inventory_state == "present"

    tgs_run3 = (await db_session.execute(stmt_tgs)).scalars().all()
    assert tgs_run3[0].inventory_state == "absent"
    assert tgs_run3[1].inventory_state == "present"

    # --- Run 4: Resources reappear in AWS ---
    client = MockELBv2Client()  # Reset to full responses
    res4 = await discover_albs(client, db_session)
    assert res4["stats"]["albs_count"] == 2
    assert res4["stats"]["target_groups_count"] == 2

    albs_run4 = (await db_session.execute(stmt_albs)).scalars().all()
    dev_alb_4, prod_alb_4 = albs_run4[0], albs_run4[1]
    assert dev_alb_4.id == dev_alb_id
    assert dev_alb_4.inventory_state == "present"
    assert dev_alb_4.last_seen_at >= dev_alb_last_seen_1

    tgs_run4 = (await db_session.execute(stmt_tgs)).scalars().all()
    tg_dev_4 = tgs_run4[0]
    assert tg_dev_4.id == tg_dev_id
    assert tg_dev_4.inventory_state == "present"
    assert tg_dev_4.last_seen_at >= tg_dev_last_seen_1

    dev_listeners_4 = (await db_session.execute(stmt_listeners)).scalars().all()
    assert dev_listeners_4[0].id == dev_listener_id
    assert dev_listeners_4[0].inventory_state == "present"

