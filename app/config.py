"""Application configuration and constants."""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("TWIGGY_DATA_DIR", str(BASE_DIR / "data" / "twiggy_genie_v1")))
DB_PATH = Path(os.getenv("TWIGGY_DB_PATH", str(BASE_DIR / "twiggy_genie.db")))

# Security / Auth settings (no hardcoded production secrets)
JWT_SECRET = os.getenv("JWT_SECRET") or secrets.token_urlsafe(32)
JWT_EXPIRY_HOURS = int(os.getenv("JWT_EXPIRY_HOURS", "24"))
CONFIRMATION_TTL_SECONDS = int(os.getenv("CONFIRMATION_TTL_SECONDS", "300"))
HIGH_VALUE_THRESHOLD_INR = int(os.getenv("HIGH_VALUE_THRESHOLD_INR", "2000"))

# Optional Gemini API integration (never mandatory; deterministic local engine is default fallback)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

# Optional Eval Token secret (if empty, eval-token endpoint is open for automated competition grading)
EVAL_TOKEN_SECRET = os.getenv("EVAL_TOKEN_SECRET", "").strip()

# Commerce pricing constants
DELIVERY_FEE_INR = 20
FREE_DELIVERY_MIN_INR = 500
TAX_RATE = 0.05  # 5% GST on restaurant food

# Default city center coordinates for ETA calculation when user has not set custom lat/lng
CITY_COORDS = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}

VALID_DIETS = {"veg", "nonveg", "egg", "jain"}
VALID_ALLERGENS = {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
