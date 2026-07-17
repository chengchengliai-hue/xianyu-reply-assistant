from __future__ import annotations

import re
from typing import Any


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", "", value).casefold()


def matches(match_type: str, patterns: list[str], text: str) -> bool:
    if not patterns:
        return False
    normalized = normalize_text(text)
    normalized_patterns = [normalize_text(str(pattern)) for pattern in patterns if str(pattern)]

    if match_type == "exact_any":
        return normalized in normalized_patterns
    if match_type == "contains_any":
        return any(pattern in normalized for pattern in normalized_patterns)
    if match_type == "contains_all":
        return bool(normalized_patterns) and all(pattern in normalized for pattern in normalized_patterns)
    if match_type == "starts_with_any":
        return any(normalized.startswith(pattern) for pattern in normalized_patterns)
    if match_type == "regex":
        for pattern in patterns:
            try:
                if re.search(str(pattern), text, re.IGNORECASE):
                    return True
            except re.error:
                continue
        return False
    return False


def conditions_match(conditions: dict[str, Any], context: Any) -> bool:
    if not conditions:
        return True

    if "first_contact" in conditions:
        if bool(conditions["first_contact"]) != bool(context.is_first_contact):
            return False

    product_fields = conditions.get("product_fields", {})
    for field, expected in product_fields.items():
        if getattr(context.product, field, None) != expected:
            return False

    for field in conditions.get("product_not_empty", []):
        value = getattr(context.product, field, None)
        if value is None or (isinstance(value, str) and not value.strip()):
            return False

    local_hour = context.now_local.hour
    if "hour_start" in conditions and local_hour < int(conditions["hour_start"]):
        return False
    if "hour_end" in conditions and local_hour >= int(conditions["hour_end"]):
        return False

    return True
