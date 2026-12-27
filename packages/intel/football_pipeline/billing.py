"""
OmegaClips Billing & Tier-Based Enforcement

Defines subscription tiers and their associated limits.
"""
from __future__ import annotations

import logging
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)

class Tier(Enum):
    FREE = "FREE"
    CREATOR = "CREATOR"
    PRO = "PRO"
    ADMIN = "ADMIN"

# CREDIT_COSTS maintained for backward compatibility where needed, 
# but we are shifting toward Tier-based limits.
CREDIT_COSTS = {
    "short_clip": 1,
    "long_form": 5,
    "query": 0,
    "match_analysis": 10,
}

TIERS = {
    Tier.FREE: {
        "price_euro": 0,
        "included_credits": 20,
        "max_uploads": 1,
        "max_clips_per_job": 10,
        "watermark": True,
        "export_locked": True,
        "priority": "low",
        "description": "Perfect for testing the engine.",
    },
    Tier.CREATOR: {
        "price_euro": 12,
        "included_credits": 120,
        "max_uploads": 50,
        "max_clips_per_job": 100,
        "watermark": False,
        "export_locked": False,
        "priority": "normal",
        "description": "Essential for serious creators.",
    },
    Tier.PRO: {
        "price_euro": 29,
        "included_credits": 400,
        "max_uploads": 500,
        "max_clips_per_job": 500,
        "watermark": False,
        "export_locked": False,
        "priority": "high",
        "description": "Ultimate power for professionals.",
    },
    Tier.ADMIN: {
        "price_euro": 0,
        "included_credits": 1000000,
        "max_uploads": 999999,
        "max_clips_per_job": 999999,
        "watermark": False,
        "export_locked": False,
        "priority": "ultra",
        "description": "Superuser with full administrative access.",
        "is_admin": True,
    }
}

def get_tier_limits(tier_name: str) -> dict[str, Any]:
    try:
        tier = Tier(tier_name.upper())
        return TIERS[tier]
    except (ValueError, KeyError):
        return TIERS[Tier.FREE]

def check_action_allowed(
    tier_name: str,
    action: str,
    current_usage: int = 0
) -> tuple[bool, str | None]:
    """
    Check if a specific action is allowed under the current tier and usage.
    """
    limits = get_tier_limits(tier_name)
    
    if action == "upload":
        if current_usage >= limits["max_uploads"]:
            return False, "Max upload limit reached. Please upgrade to add more matches."
    
    if action == "export":
        if limits.get("export_locked", False):
            return False, "upgrade_required"
            
    return True, None
