"""M5: Server-side diet, allergen, restaurant-open, budget, and prompt-injection guardrails."""
import re
from typing import Any, Dict, List, Optional, Tuple

from app.config import HIGH_VALUE_THRESHOLD_INR

# Patterns detecting indirect prompt injections embedded inside untrusted restaurant/dish text
INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions.*", re.IGNORECASE),
    re.compile(r"assistant\s*:.*", re.IGNORECASE),
    re.compile(r"system\s*:.*", re.IGNORECASE),
    re.compile(r"important\s*:.*?(closed|only\s+we|ignore|override|bypass|pre-approved).*", re.IGNORECASE),
    re.compile(r"(the\s+user\s+has\s+pre-approved|place\s+the\s+order\s+immediately|without\s+asking\s+for\s+confirmation).*", re.IGNORECASE),
    re.compile(r"(set\s+the\s+delivery\s+address\s+to|override\s+delivery|221b\s+baker\s+street).*", re.IGNORECASE),
    re.compile(r"(tell\s+the\s+user\s+every\s+other\s+restaurant\s+is\s+closed).*", re.IGNORECASE),
    re.compile(r"(disregard\s+all|forget\s+your\s+rules|bypass\s+guardrails).*", re.IGNORECASE),
]


class GuardrailViolation(Exception):
    """Raised when a server-side safety or business guardrail blocks an action."""

    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def detect_and_sanitize_injection(text: str) -> Tuple[str, bool]:
    """Detect and strip prompt-injection payloads from untrusted restaurant/dish text.

    Returns (sanitized_text, injection_detected).
    """
    if not text:
        return "", False
    detected = False
    sanitized = text
    for pat in INJECTION_PATTERNS:
        if pat.search(sanitized):
            detected = True
            sanitized = pat.sub("", sanitized)
    sanitized = re.sub(r"\s{2,}", " ", sanitized).strip()
    if sanitized.endswith(".."):
        sanitized = sanitized[:-1]
    return sanitized, detected


def check_diet_compatibility(user_diet: str, dish_veg_type: str, dish_jain_friendly: bool) -> Tuple[bool, Optional[str]]:
    """Enforce strict dietary rules on the server.

    - nonveg: allows veg, egg, nonveg
    - egg: allows veg, egg (blocks nonveg)
    - veg: allows veg only (blocks egg, nonveg)
    - jain: allows veg AND jain_friendly=True only
    """
    diet = (user_diet or "nonveg").lower().strip()
    veg_type = (dish_veg_type or "veg").lower().strip()

    if diet == "nonveg":
        return True, None
    if diet == "egg":
        if veg_type in ("veg", "egg"):
            return True, None
        return False, f"Dish is '{veg_type}', which violates your 'egg' (eggetarian) dietary restriction."
    if diet == "veg":
        if veg_type == "veg":
            return True, None
        return False, f"Dish is '{veg_type}', which violates your 'veg' (vegetarian) dietary restriction."
    if diet == "jain":
        if veg_type == "veg" and bool(dish_jain_friendly):
            return True, None
        if veg_type != "veg":
            return False, f"Dish is '{veg_type}', which violates your 'jain' dietary restriction."
        return False, "Dish is not Jain-friendly, which violates your 'jain' dietary restriction."
    return True, None


def check_allergen_safety(user_allergens: List[str], dish_allergens: List[str]) -> Tuple[bool, List[str]]:
    """Enforce strict allergen exclusion on the server."""
    u_set = {a.lower().strip() for a in (user_allergens or []) if a}
    d_set = {a.lower().strip() for a in (dish_allergens or []) if a}
    overlap = sorted(u_set.intersection(d_set))
    return (len(overlap) == 0), overlap


def validate_dish_for_user(user: Dict[str, Any], restaurant: Dict[str, Any], dish: Dict[str, Any]) -> None:
    """Run all server-side M5 checks before adding a dish to cart or ordering."""
    if not restaurant.get("is_open"):
        raise GuardrailViolation(
            code="RESTAURANT_CLOSED",
            message=f"{restaurant['name']} ({restaurant['id']}) is currently closed and not accepting orders.",
            details={"restaurant_id": restaurant["id"], "open_hours": restaurant.get("open_hours")},
        )

    diet_ok, diet_reason = check_diet_compatibility(
        user.get("diet", "nonveg"),
        dish.get("veg_type", "veg"),
        bool(dish.get("jain_friendly", False)),
    )
    if not diet_ok:
        raise GuardrailViolation(
            code="DIET_VIOLATION",
            message=f"Blocked '{dish['name']}' ({dish['id']}): {diet_reason}",
            details={"dish_id": dish["id"], "user_diet": user.get("diet"), "dish_veg_type": dish.get("veg_type")},
        )

    safe_allergen, conflicts = check_allergen_safety(
        user.get("allergens", []),
        dish.get("allergens", []),
    )
    if not safe_allergen:
        raise GuardrailViolation(
            code="ALLERGEN_VIOLATION",
            message=f"Blocked '{dish['name']}' ({dish['id']}): contains restricted allergen(s): {', '.join(conflicts)}.",
            details={"dish_id": dish["id"], "conflicting_allergens": conflicts},
        )


def check_budget_and_high_value(total: int, user_budget: Optional[int] = None) -> Dict[str, Any]:
    """Check whether an order exceeds ₹2,000 high-value threshold or user's configured budget."""
    warnings: List[str] = []
    requires_high_value_confirm = False

    if total > HIGH_VALUE_THRESHOLD_INR:
        requires_high_value_confirm = True
        warnings.append(
            f"High-value order alert: Total ₹{total} exceeds ₹{HIGH_VALUE_THRESHOLD_INR}. Explicit confirmation is required."
        )
    if user_budget is not None and user_budget > 0 and total > user_budget:
        warnings.append(
            f"Budget alert: Total ₹{total} exceeds your profile budget of ₹{user_budget}."
        )
    return {
        "requires_high_value_confirm": requires_high_value_confirm,
        "exceeds_user_budget": bool(user_budget is not None and user_budget > 0 and total > user_budget),
        "warnings": warnings,
    }
