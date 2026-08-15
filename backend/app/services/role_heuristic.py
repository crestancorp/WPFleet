"""Shared role classification heuristics for WPFleet infrastructure discovery.

Evaluates resource tags and name hints to classify instances into intended roles:
'prod', 'dev', or 'unknown'.

Adheres to strict conservative classification: if signals are contradictory,
ambiguous, or absent, 'unknown' is returned to prevent automated actions on unverified resources.
"""
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Union

# Keywords for intended role classification
PROD_KEYWORDS: Set[str] = {
    "prod",
    "production",
    "live",
    "primary",
    "master",
    "release",
    "prd",
}

DEV_KEYWORDS: Set[str] = {
    "dev",
    "development",
    "developer",
    "staging",
    "stg",
    "stage",
    "test",
    "testing",
    "qa",
    "uat",
    "nonprod",
    "preprod",
    "notprod",
    "sandbox",
    "demo",
}

NON_PROD_COMPOUNDS: Set[str] = {
    "non-prod",
    "nonprod",
    "not-prod",
    "pre-prod",
    "preprod",
}

STANDARD_TAG_KEYS: Set[str] = {
    "environment",
    "env",
    "stage",
    "role",
    "tier",
    "type",
    "name",
    "app",
    "application",
    "service",
    "stack",
    "cluster",
    "target",
    "app-env",
    "app_env",
    "department",
    "owner",
    "project",
}


def parse_tags_dict(tags: Any) -> Dict[str, str]:
    """Convert AWS TagList format or existing dictionary to a standard string dictionary."""
    if not tags:
        return {}
    if isinstance(tags, dict):
        return {str(k): str(v) for k, v in tags.items() if v is not None}
    if isinstance(tags, (list, tuple, set)):
        result: Dict[str, str] = {}
        for item in tags:
            if isinstance(item, dict):
                k = item.get("Key") if "Key" in item else item.get("key")
                v = item.get("Value") if "Value" in item else item.get("value")
                if k is not None and v is not None:
                    result[str(k)] = str(v)
        return result
    return {}


def _tokenize(text: str) -> Set[str]:
    """Normalize and tokenize text into lowercase words.

    Transforms non-prod compounds (e.g. non-prod -> nonprod, pre-prod -> preprod)
    prior to splitting by punctuation and whitespace so 'prod' inside 'non-prod'
    does not trigger a false production classification.
    """
    if not text:
        return set()
    cleaned = str(text).lower().strip()
    # Normalize non-prod compound phrases before splitting on hyphens/underscores/slashes
    cleaned = re.sub(r"\b(non|not|pre)[-_.\s/]+prod\b", r"\1prod", cleaned)
    tokens = set(re.split(r"[-_.\s/]+", cleaned)) - {""}
    return tokens


def classify_intended_role(
    tags: Any = None,
    name_hints: Optional[Union[Sequence[str], str]] = None,
    *,
    identifier: str = "",
    endpoint: Optional[str] = None,
    **kwargs: Any,
) -> str:
    """Heuristic to classify intended role ('prod', 'dev', 'unknown') from tags and naming hints.

    Evaluation hierarchy:
    1. Resource Tags (highest confidence):
       Inspects tag values (e.g. Environment, Role, Name, Stage, Tier, env, app-env, etc.)
       and non-standard tag keys for prod/dev keywords.
       If both dev and prod signals are present in tags -> 'unknown' (conflicting).
       If exclusively prod signals -> 'prod'.
       If exclusively dev signals -> 'dev'.
    2. Name Hints / Identifier / Endpoint (fallback if tags have no classification):
       Tokenizes names, hostnames, endpoints, and identifiers.
       If both dev and prod signals are present -> 'unknown'.
       If exclusively prod signals -> 'prod'.
       If exclusively dev signals -> 'dev'.
    3. Fallback:
       Returns 'unknown' if indicators are missing or contradictory.
    """
    tag_dict = parse_tags_dict(tags)

    # 1. Evaluate tags if present
    if tag_dict:
        tag_has_prod = False
        tag_has_dev = False

        for k, v in tag_dict.items():
            k_lower = str(k).lower().strip()
            v_tokens = _tokenize(str(v))
            k_tokens = _tokenize(k_lower) - STANDARD_TAG_KEYS

            # Check for prod keywords
            if (v_tokens & PROD_KEYWORDS) or (k_tokens & PROD_KEYWORDS):
                tag_has_prod = True

            # Check for dev keywords
            if (v_tokens & DEV_KEYWORDS) or (k_tokens & DEV_KEYWORDS):
                tag_has_dev = True

        if tag_has_prod and not tag_has_dev:
            return "prod"
        if tag_has_dev and not tag_has_prod:
            return "dev"
        if tag_has_prod and tag_has_dev:
            return "unknown"

    # 2. Evaluate name hints / identifier / endpoint
    hints: List[str] = []
    if isinstance(name_hints, str):
        hints.append(name_hints)
    elif isinstance(name_hints, (list, tuple, set)):
        for h in name_hints:
            if h and isinstance(h, str):
                hints.append(h)

    if identifier and isinstance(identifier, str):
        hints.append(identifier)
    if endpoint and isinstance(endpoint, str):
        hints.append(endpoint)

    if hints:
        hint_has_prod = False
        hint_has_dev = False

        for hint in hints:
            tokens = _tokenize(hint)
            if tokens & PROD_KEYWORDS:
                hint_has_prod = True
            if tokens & DEV_KEYWORDS:
                hint_has_dev = True

        if hint_has_prod and not hint_has_dev:
            return "prod"
        if hint_has_dev and not hint_has_prod:
            return "dev"
        if hint_has_prod and hint_has_dev:
            return "unknown"

    return "unknown"


# Backwards-compatible alias for existing callers/tests
classify_rds_intended_role = classify_intended_role
