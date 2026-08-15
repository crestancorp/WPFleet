"""Comprehensive unit tests for shared role classification heuristics (Task R20 / Finding M9).

Tests:
1. Reconciled dev/prod vocabulary across EC2 and RDS tags.
2. Single tokenizer behavior and non-prod compound normalization.
3. Adversarial fixture classification ('masterclass-site', 'demo-live', conflicting tags).
4. Name hints, identifier, and endpoint fallback hierarchy.
5. Backwards-compatible alias classify_rds_intended_role.
6. parse_tags_dict standard format conversion.
"""
import pytest

from app.services.role_heuristic import (
    DEV_KEYWORDS,
    NON_PROD_COMPOUNDS,
    PROD_KEYWORDS,
    STANDARD_TAG_KEYS,
    _tokenize,
    classify_intended_role,
    classify_rds_intended_role,
    parse_tags_dict,
)


# ---------------------------------------------------------------------------
# Tests: parse_tags_dict
# ---------------------------------------------------------------------------

def test_parse_tags_dict_formats():
    """Verify parse_tags_dict handles dicts, AWS lists, lowercase lists, and empty inputs."""
    assert parse_tags_dict({"Environment": "prod", "Name": "wp-1"}) == {
        "Environment": "prod",
        "Name": "wp-1",
    }
    assert parse_tags_dict([
        {"Key": "Environment", "Value": "dev"},
        {"Key": "Role", "Value": "web"},
    ]) == {"Environment": "dev", "Role": "web"}
    assert parse_tags_dict([
        {"key": "env", "value": "staging"},
        {"key": "tier", "value": "frontend"},
    ]) == {"env": "staging", "tier": "frontend"}
    assert parse_tags_dict([]) == {}
    assert parse_tags_dict({}) == {}
    assert parse_tags_dict(None) == {}
    assert parse_tags_dict(12345) == {}


# ---------------------------------------------------------------------------
# Tests: Tokenizer and Non-Prod Normalization
# ---------------------------------------------------------------------------

def test_tokenize_normalization():
    """Verify tokenizer splits punctuation, lowercases, and normalizes non-prod phrases."""
    # Non-prod compounds should not yield 'prod' token
    assert "prod" not in _tokenize("non-prod")
    assert "nonprod" in _tokenize("non-prod")
    assert "prod" not in _tokenize("pre-prod")
    assert "preprod" in _tokenize("pre-prod")
    assert "prod" not in _tokenize("not-prod")
    assert "notprod" in _tokenize("not-prod")
    assert "prod" not in _tokenize("non_prod")
    assert "prod" not in _tokenize("non.prod")

    # Regular tokenization
    assert _tokenize("wp-prod-host01") == {"wp", "prod", "host01"}
    assert _tokenize("wordpress_staging_aurora/v2") == {"wordpress", "staging", "aurora", "v2"}
    assert _tokenize("demo.live-test") == {"demo", "live", "test"}
    assert _tokenize("") == set()
    assert _tokenize(None) == set()


# ---------------------------------------------------------------------------
# Tests: Tag-Based Role Classification (EC2 and RDS Fixtures)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "tags,expected_role",
    [
        # Production keyword fixtures
        ({"Environment": "production"}, "prod"),
        ({"Environment": "prod"}, "prod"),
        ({"env": "prd"}, "prod"),
        ({"Role": "prod-web"}, "prod"),
        ({"Stage": "live"}, "prod"),
        ({"Stage": "master"}, "prod"),
        ({"tier": "primary"}, "prod"),
        ({"app-env": "release"}, "prod"),
        ({"app_env": "prod"}, "prod"),
        ({"Name": "wp-prod-01"}, "prod"),
        ([{"Key": "Environment", "Value": "Production"}], "prod"),
        ([{"Key": "env", "Value": "prod"}], "prod"),
        ([{"key": "stage", "value": "live"}], "prod"),
        ({"prod": "true"}, "prod"),

        # Development keyword fixtures
        ({"Environment": "dev"}, "dev"),
        ({"Environment": "development"}, "dev"),
        ({"Role": "dev-wordpress"}, "dev"),
        ({"Role": "developer"}, "dev"),
        ({"Stage": "staging"}, "dev"),
        ({"Stage": "stg"}, "dev"),
        ({"Stage": "stage"}, "dev"),
        ({"Name": "sonicarts-dev"}, "dev"),
        ({"env": "test"}, "dev"),
        ({"Stage": "testing"}, "dev"),
        ({"Stage": "qa"}, "dev"),
        ({"Role": "sandbox"}, "dev"),
        ({"tier": "uat"}, "dev"),
        ({"Role": "demo"}, "dev"),
        ({"Environment": "non-prod"}, "dev"),
        ({"Environment": "nonprod"}, "dev"),
        ({"Environment": "pre-prod"}, "dev"),
        ({"Environment": "preprod"}, "dev"),
        ({"Environment": "not-prod"}, "dev"),
        ([{"Key": "Name", "Value": "wpfleet-staging-app"}], "dev"),
        ([{"Key": "env", "Value": "staging"}], "dev"),
        ([{"Key": "Role", "Value": "development"}], "dev"),
        ([{"key": "role", "value": "test"}], "dev"),
        ({"dev": "true"}, "dev"),

        # Unclassified / Empty
        ({}, "unknown"),
        (None, "unknown"),
        ({"Department": "IT"}, "unknown"),
        ({"Tier": "database"}, "unknown"),
        ({"Owner": "BI", "Project": "Analytics"}, "unknown"),
    ],
)
def test_classify_intended_role_tags(tags, expected_role):
    """Verify tag heuristic classifies prod and dev correctly and returns unknown for unclassified tags."""
    assert classify_intended_role(tags=tags) == expected_role


# ---------------------------------------------------------------------------
# Tests: Adversarial & Conflicting Fixtures
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "tags,name_hints,description",
    [
        # 'masterclass-site' should NOT match 'master' keyword
        (None, ["masterclass-site"], "masterclass-site in name_hints"),
        ({"Name": "masterclass-site"}, None, "masterclass-site in Name tag"),
        ({"Environment": "masterclass-site"}, None, "masterclass-site in Environment tag"),
        ({"Stage": "masterclass"}, None, "masterclass in Stage tag"),

        # 'demo-live' contains both 'demo' (dev) and 'live' (prod)
        (None, ["demo-live"], "demo-live in name_hints"),
        ({"Name": "demo-live"}, None, "demo-live in Name tag"),
        ({"Environment": "demo-live"}, None, "demo-live in Environment tag"),

        # Conflicting tags
        ({"Environment": "prod", "Role": "dev"}, None, "Conflicting Environment=prod and Role=dev"),
        ({"Environment": "dev", "Name": "wp-prod-box"}, None, "Conflicting Environment=dev and Name=wp-prod-box"),
        ({"Name": "dev-to-prod-sync"}, None, "dev-to-prod-sync in Name tag"),
        ({"Stage": "staging", "Tier": "primary"}, None, "Conflicting Stage=staging and Tier=primary"),
        ({"app-env": "prd", "Role": "qa"}, None, "Conflicting app-env=prd and Role=qa"),
        ({"Role": "sandbox", "env": "production"}, None, "Conflicting Role=sandbox and env=production"),

        # Substring / compound ambiguities
        (None, ["prod-dev-mixed-cluster"], "prod-dev-mixed-cluster in name_hints"),
        (None, ["dev-master-sync"], "dev-master-sync in name_hints"),
        ({"Name": "production-demo-server"}, None, "production-demo-server in Name tag"),
    ],
)
def test_classify_intended_role_adversarial_fixtures(tags, name_hints, description):
    """Verify adversarial, conflicting, and ambiguous fixtures strictly return 'unknown'."""
    assert classify_intended_role(tags=tags, name_hints=name_hints) == "unknown", f"Failed on: {description}"


# ---------------------------------------------------------------------------
# Tests: Name Hints / Identifier / Endpoint Fallback
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "name_hints,expected_role",
    [
        # Prod name hints
        (["wp-prod-db"], "prod"),
        (["wordpress-production-mysql"], "prod"),
        (["wpfleet-live-database"], "prod"),
        (["prd-wp-cluster"], "prod"),
        (["wp-primary-db.internal"], "prod"),
        (["wp-master-node"], "prod"),
        (["wp-release-candidate-db"], "prod"),
        (["wp-prod-mysql-01.c12345678901.us-west-2.rds.amazonaws.com"], "prod"),

        # Dev name hints
        (["wp-dev-db"], "dev"),
        (["wordpress-staging-aurora"], "dev"),
        (["wp-test-instance"], "dev"),
        (["wp-sandbox-mysql"], "dev"),
        (["wp-uat-db"], "dev"),
        (["qa-wordpress"], "dev"),
        (["stg-wordpress-app"], "dev"),
        (["wp-nonprod-host"], "dev"),
        (["wp-non-prod-host"], "dev"),
        (["wp-staging-aurora.cluster-c12345678901.us-west-2.rds.amazonaws.com"], "dev"),

        # Unknown name hints
        (["shared-generic-db"], "unknown"),
        (["analytics-warehouse-01"], "unknown"),
        (["wordpress-custom-cluster"], "unknown"),
        ([], "unknown"),
        (None, "unknown"),
    ],
)
def test_classify_intended_role_name_hints(name_hints, expected_role):
    """Verify name hints correctly classify prod/dev when tags are absent."""
    assert classify_intended_role(tags=None, name_hints=name_hints) == expected_role


# ---------------------------------------------------------------------------
# Tests: Tag vs Name Hint Precedence
# ---------------------------------------------------------------------------

def test_tag_precedence_over_name_hints():
    """Verify high-confidence resource tags take precedence over name hints."""
    # Tag says prod, name hint has no role
    assert classify_intended_role(
        tags={"Environment": "production"},
        name_hints=["custom-generic-db"],
    ) == "prod"

    # Tag says dev, name hint has no role
    assert classify_intended_role(
        tags={"env": "dev"},
        name_hints=["custom-generic-db"],
    ) == "dev"

    # Unclassified tag falls back to name hint
    assert classify_intended_role(
        tags={"Department": "Engineering"},
        name_hints=["wp-prod-db"],
    ) == "prod"

    assert classify_intended_role(
        tags={"Department": "Engineering"},
        name_hints=["wp-dev-db"],
    ) == "dev"

    assert classify_intended_role(
        tags={"Department": "Engineering"},
        name_hints=["analytics-db"],
    ) == "unknown"


# ---------------------------------------------------------------------------
# Tests: classify_rds_intended_role Backwards-Compatible Wrapper
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "identifier,endpoint,tags,expected_role",
    [
        ("wp-prod-db", "wp-prod-db.xyz.rds.amazonaws.com", None, "prod"),
        ("wp-staging-aurora", "wp-staging-aurora.xyz.rds.amazonaws.com", None, "dev"),
        ("custom-db", None, {"Environment": "production"}, "prod"),
        ("custom-db", None, [{"Key": "env", "Value": "staging"}], "dev"),
        ("shared-db", "shared-db.xyz.rds.amazonaws.com", {"Owner": "Ops"}, "unknown"),
        ("masterclass-site", "masterclass-site.xyz.rds.amazonaws.com", None, "unknown"),
        ("demo-live", None, None, "unknown"),
    ],
)
def test_classify_rds_intended_role_compatibility(identifier, endpoint, tags, expected_role):
    """Verify classify_rds_intended_role backwards-compatible signature matches classify_intended_role."""
    role = classify_rds_intended_role(identifier=identifier, endpoint=endpoint, tags=tags)
    assert role == expected_role
