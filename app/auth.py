"""M1: Authentication, JWT Bearer tokens, eval-token issuance, and user profile management."""
import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends, HTTPException, Header, status

from app.config import CITY_COORDS, JWT_EXPIRY_HOURS, JWT_SECRET, VALID_ALLERGENS, VALID_DIETS
from app.database import get_connection


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt_str = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_str.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt_str}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, salt_str, expected_hex = stored_hash.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        computed = hash_password(password, salt=salt_str)
        return hmac.compare_digest(computed, stored_hash)
    except Exception:
        return False


def create_access_token(user_id: str, email: str, expires_in_seconds: Optional[int] = None) -> str:
    now = int(time.time())
    exp = now + (expires_in_seconds if expires_in_seconds is not None else JWT_EXPIRY_HOURS * 3600)
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"sub": user_id, "email": email, "iat": now, "exp": exp}
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def decode_access_token(token: str) -> Dict[str, Any]:
    try:
        parts = token.strip().split(".")
        if len(parts) != 3:
            raise ValueError("Malformed token")
        h_b64, p_b64, s_b64 = parts
        signing_input = f"{h_b64}.{p_b64}".encode("ascii")
        expected_sig = hmac.new(JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
        actual_sig = _b64url_decode(s_b64)
        if not hmac.compare_digest(expected_sig, actual_sig):
            raise ValueError("Invalid token signature")
        payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
        if payload.get("exp", 0) < int(time.time()):
            raise ValueError("Token expired")
        return payload
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired bearer token: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _row_to_user(row) -> Dict[str, Any]:
    city = row["city"] or "Bengaluru"
    default_lat, default_lng = CITY_COORDS.get(city, CITY_COORDS["Bengaluru"])
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "city": city,
        "diet": row["diet"],
        "allergens": json.loads(row["allergens"] or "[]"),
        "address": row["address"],
        "lat": row["lat"] if row["lat"] is not None else default_lat,
        "lng": row["lng"] if row["lng"] is not None else default_lng,
        "budget": row["budget"],
        "created_at": row["created_at"],
    }


def sanitize_diet(diet: Optional[str]) -> str:
    d = (diet or "nonveg").lower().strip()
    if d in ("vegetarian", "v"):
        d = "veg"
    elif d in ("non-veg", "non_veg", "any", "all"):
        d = "nonveg"
    elif d in ("eggetarian",):
        d = "egg"
    if d not in VALID_DIETS:
        raise HTTPException(status_code=400, detail=f"Invalid diet '{diet}'. Valid: {sorted(VALID_DIETS)}")
    return d


def sanitize_allergens(allergens: Optional[List[str]]) -> List[str]:
    if not allergens:
        return []
    cleaned = []
    for a in allergens:
        norm = a.lower().strip().replace(" ", "_").replace("-", "_")
        if norm == "peanuts":
            norm = "peanut"
        elif norm == "tree_nuts" or norm == "nuts":
            norm = "tree_nut"
        elif norm == "eggs":
            norm = "egg"
        if norm:
            cleaned.append(norm)
    return sorted(set(cleaned))


def register_user(
    email: str,
    password: str,
    name: str,
    city: str = "Bengaluru",
    diet: str = "nonveg",
    allergens: Optional[List[str]] = None,
    address: str = "MG Road, Central",
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    budget: Optional[int] = None,
) -> Dict[str, Any]:
    email_norm = email.strip().lower()
    if not email_norm or "@" not in email_norm:
        raise HTTPException(status_code=400, detail="Valid email address is required.")
    if len(password) < 4:
        raise HTTPException(status_code=400, detail="Password must be at least 4 characters.")

    diet_norm = sanitize_diet(diet)
    allergens_norm = sanitize_allergens(allergens)
    city_norm = city.strip() if (city and city.strip()) else "Bengaluru"
    default_lat, default_lng = CITY_COORDS.get(city_norm, CITY_COORDS["Bengaluru"])
    user_id = f"U_{uuid.uuid4().hex[:10]}"
    now_iso = datetime.now(timezone.utc).isoformat()

    conn = get_connection()
    try:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email_norm,)).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="An account with this email already exists.")
        conn.execute(
            """
            INSERT INTO users (id, email, password_hash, name, city, diet, allergens, address, lat, lng, budget, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                email_norm,
                hash_password(password),
                name.strip() or email_norm.split("@")[0],
                city_norm,
                diet_norm,
                json.dumps(allergens_norm),
                address.strip() or f"Central {city_norm}",
                lat if lat is not None else default_lat,
                lng if lng is not None else default_lng,
                budget,
                now_iso,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _row_to_user(row)
    finally:
        conn.close()


def authenticate_user(email: str, password: str) -> Dict[str, Any]:
    email_norm = email.strip().lower()
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email_norm,)).fetchone()
        if not row or not verify_password(password, row["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid email or password.")
        return _row_to_user(row)
    finally:
        conn.close()


def get_user_by_id(user_id: str) -> Optional[Dict[str, Any]]:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _row_to_user(row) if row else None
    finally:
        conn.close()


def update_user_profile(user_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="User not found.")
        current = _row_to_user(row)

        name = updates.get("name", current["name"])
        city = (updates.get("city") or current["city"]).strip() or current["city"]
        diet = sanitize_diet(updates["diet"]) if "diet" in updates and updates["diet"] is not None else current["diet"]
        allergens = (
            sanitize_allergens(updates["allergens"])
            if "allergens" in updates and updates["allergens"] is not None
            else current["allergens"]
        )
        address = updates.get("address", current["address"]) or current["address"]
        if "city" in updates and updates["city"] != current["city"] and "lat" not in updates and "lng" not in updates:
            lat, lng = CITY_COORDS.get(city, CITY_COORDS["Bengaluru"])
        else:
            lat = updates.get("lat", current["lat"])
            lng = updates.get("lng", current["lng"])
        budget = updates["budget"] if "budget" in updates else current["budget"]

        conn.execute(
            """
            UPDATE users
            SET name = ?, city = ?, diet = ?, allergens = ?, address = ?, lat = ?, lng = ?, budget = ?
            WHERE id = ?
            """,
            (name, city, diet, json.dumps(allergens), address, lat, lng, budget, user_id),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _row_to_user(updated)
    finally:
        conn.close()


def issue_eval_token(
    email: Optional[str] = None,
    name: str = "Eval User",
    city: str = "Bengaluru",
    diet: str = "nonveg",
    allergens: Optional[List[str]] = None,
    address: Optional[str] = None,
    budget: Optional[int] = None,
) -> Dict[str, Any]:
    """Create or update an evaluation user and return a fresh Bearer token."""
    eval_email = (email or f"eval_{uuid.uuid4().hex[:8]}@twiggy.test").strip().lower()
    diet_norm = sanitize_diet(diet)
    allergens_norm = sanitize_allergens(allergens)
    city_norm = city.strip() if (city and city.strip()) else "Bengaluru"
    lat, lng = CITY_COORDS.get(city_norm, CITY_COORDS["Bengaluru"])
    addr = address or f"Central {city_norm}"

    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (eval_email,)).fetchone()
        if row:
            user_id = row["id"]
            conn.execute(
                """
                UPDATE users SET name = ?, city = ?, diet = ?, allergens = ?, address = ?, lat = ?, lng = ?, budget = ?
                WHERE id = ?
                """,
                (name, city_norm, diet_norm, json.dumps(allergens_norm), addr, lat, lng, budget, user_id),
            )
            conn.commit()
            user = _row_to_user(conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())
        else:
            conn.close()
            user = register_user(
                email=eval_email,
                password=secrets.token_urlsafe(12),
                name=name,
                city=city_norm,
                diet=diet_norm,
                allergens=allergens_norm,
                address=addr,
                lat=lat,
                lng=lng,
                budget=budget,
            )
            conn = None
    finally:
        if conn is not None:
            conn.close()

    token = create_access_token(user["id"], user["email"])
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user,
    }


def extract_bearer_token(authorization: Optional[str]) -> str:
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header must use format: Bearer <token>",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return parts[1].strip()


def get_current_user(authorization: Optional[str] = Header(default=None)) -> Dict[str, Any]:
    token = extract_bearer_token(authorization)
    payload = decode_access_token(token)
    user = get_user_by_id(payload["sub"])
    if not user:
        raise HTTPException(status_code=401, detail="User associated with token no longer exists.")
    return user


def issue_fresh_eval_user_token(
    diet: str = "nonveg",
    allergens: Optional[List[str]] = None,
    city: str = "Bengaluru",
    budget: Optional[int] = None,
    name: Optional[str] = None,
    address: Optional[str] = None,
) -> Dict[str, str]:
    """Create a brand-new isolated user on every call and return exact contract {"token": "<JWT>"}."""
    unique_suffix = uuid.uuid4().hex[:12]
    eval_email = f"eval_{unique_suffix}@twiggy.test"
    city_norm = city.strip() if (city and city.strip()) else "Bengaluru"
    lat, lng = CITY_COORDS.get(city_norm, CITY_COORDS["Bengaluru"])
    user = register_user(
        email=eval_email,
        password=secrets.token_urlsafe(16),
        name=(name or f"Eval User {unique_suffix[:6]}").strip(),
        city=city_norm,
        diet=diet,
        allergens=allergens,
        address=(address or f"Central {city_norm}").strip(),
        lat=lat,
        lng=lng,
        budget=budget,
    )
    token = create_access_token(user["id"], user["email"])
    return {"token": token}
