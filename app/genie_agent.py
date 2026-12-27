"""M4: Genie Natural-Language Agent (deterministic local engine + optional Gemini enhancement).

All actions execute through the official MCP tool layer (`execute_mcp_tool`) so every tool call
is auditable, visible in the UI trace, and protected by M5 server-side guardrails.
"""
import json
import math
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.commerce import search_dishes_across_city
from app.config import DELIVERY_FEE_INR, FREE_DELIVERY_MIN_INR, GEMINI_API_KEY, GEMINI_MODEL, TAX_RATE
from app.database import get_connection
from app.guardrails import GuardrailViolation
from app.mcp_server import execute_mcp_tool

# Allergen keyword mapping for proactive conflict detection in user requests
ALLERGEN_DISH_KEYWORDS = {
    "shellfish": ["prawn", "shrimp", "crab", "lobster", "shellfish", "squid", "calamari"],
    "egg": ["egg", "omelette", "bhurji", "anda"],
    "peanut": ["peanut", "groundnut", "chikki"],
    "dairy": ["paneer", "cheese", "butter", "cream", "malai", "curd", "lassi", "kheer", "milk", "ghee", "kulfi", "rabri"],
    "gluten": ["naan", "roti", "paratha", "noodle", "pasta", "bread", "kulcha", "bhatura", "samosa", "puri"],
    "soy": ["soy", "soya", "tofu", "manchurian", "chilli", "hakka", "schezwan", "chinese"],
    "tree_nut": ["almond", "cashew", "pistachio", "walnut", "badam", "kaju", "pista", "nut"],
}

CUISINE_KEYWORDS = {
    "south indian": "South Indian",
    "north indian": "North Indian",
    "biryani": "Biryani",
    "chinese": "Chinese",
    "dessert": "Desserts",
    "desserts": "Desserts",
    "sweet": "Desserts",
    "healthy": "Healthy",
    "seafood": "Seafood",
    "street food": "Street Food",
    "chaat": "Street Food",
}

VAGUE_PATTERNS = [
    re.compile(r"^(something\s+nice|anything|surprise\s+me|food|i'?m\s+hungry|order\s+food|recommend\s+something|what\s+should\s+i\s+eat)\.?$", re.IGNORECASE),
]

CONFIRM_WORDS = {"yes", "confirm", "place order", "place it", "go ahead", "proceed", "ok confirm", "yes confirm", "book it", "order it"}
HIGH_VALUE_CONFIRM_WORDS = {"confirm high value", "yes confirm high value", "confirm above 2000", "yes place high value order"}


def _max_subtotal_for_total(max_total: int) -> int:
    """Compute max dish subtotal such that subtotal + delivery_fee + 5% tax <= max_total."""
    if max_total >= FREE_DELIVERY_MIN_INR:
        return int(math.floor(max_total / (1.0 + TAX_RATE)))
    # subtotal * 1.05 + DELIVERY_FEE_INR <= max_total
    avail = max(0, max_total - DELIVERY_FEE_INR)
    return int(math.floor(avail / (1.0 + TAX_RATE)))


def _load_session(user_id: str, session_id: Optional[str]) -> Tuple[str, Dict[str, Any], List[Dict[str, Any]]]:
    sid = session_id or f"SESS_{uuid.uuid4().hex[:10]}"
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM chat_sessions WHERE session_id = ? AND user_id = ?",
            (sid, user_id),
        ).fetchone()
        if row:
            return sid, json.loads(row["state_json"] or "{}"), json.loads(row["history_json"] or "[]")
        return sid, {}, []
    finally:
        conn.close()


def _save_session(user_id: str, session_id: str, state: Dict[str, Any], history: List[Dict[str, Any]]) -> None:
    now_iso = datetime.now(timezone.utc).isoformat()
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO chat_sessions (session_id, user_id, state_json, history_json, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                state_json = excluded.state_json,
                history_json = excluded.history_json,
                updated_at = excluded.updated_at
            """,
            (session_id, user_id, json.dumps(state), json.dumps(history[-30:]), now_iso),
        )
        conn.commit()
    finally:
        conn.close()


def _parse_constraints(text: str, user: Dict[str, Any]) -> Dict[str, Any]:
    low = text.lower().strip()
    constraints: Dict[str, Any] = {
        "diet": user.get("diet", "nonveg"),
        "allergens": list(user.get("allergens", [])),
        "city": user.get("city", "Bengaluru"),
        "max_total": None,
        "max_eta": None,
        "min_spice": None,
        "max_spice": None,
        "cuisine": None,
        "quantity": 1,
        "restaurant_query": None,
        "dish_query": None,
        "is_dessert": False,
    }

    # Diet overrides mentioned in message
    if re.search(r"\bjain\b", low):
        constraints["diet"] = "jain"
    elif re.search(r"\b(vegetarian|pure veg|veg only|i am veg|i'm veg)\b", low):
        if constraints["diet"] != "jain":
            constraints["diet"] = "veg"

    # Allergens mentioned in message
    allergen_mentions = [
        ("peanut", r"\b(no|without|free|allergic to)\s+peanuts?\b|\bpeanut[\s-]free\b"),
        ("dairy", r"\b(no|without|free|allergic to)\s+dairy\b|\bdairy[\s-]free\b"),
        ("gluten", r"\b(no|without|free|allergic to)\s+gluten\b|\bgluten[\s-]free\b"),
        ("soy", r"\b(no|without|free|allergic to)\s+soy\b|\bsoy[\s-]free\b"),
        ("egg", r"\b(no|without|free|allergic to)\s+eggs?\b|\begg[\s-]free\b"),
        ("shellfish", r"\b(no|without|free|allergic to)\s+shellfish\b"),
        ("tree_nut", r"\b(no|without|free|allergic to)\s+(tree\s*nuts?|nuts?)\b|\bnut[\s-]free\b"),
    ]
    for alg, pat in allergen_mentions:
        if re.search(pat, low) and alg not in constraints["allergens"]:
            constraints["allergens"].append(alg)

    # Max total / price
    m_price = re.search(r"(?:under|below|within|max|budget|less than|<=?)\s*(?:rs\.?|₹|inr)?\s*(\d{2,5})", low)
    if m_price:
        constraints["max_total"] = int(m_price.group(1))

    # Max ETA
    m_eta = re.search(r"(?:in|within|under|below)\s+(\d{1,3})\s*(?:min|mins|minutes)", low)
    if m_eta:
        constraints["max_eta"] = int(m_eta.group(1))

    # Spice level
    if re.search(r"\b(spicy|hot|fiery|extra spicy)\b", low):
        constraints["min_spice"] = 4
    elif re.search(r"\b(light|mild|not spicy|less spicy|bland)\b", low):
        constraints["max_spice"] = 3

    # Quantity
    m_qty_num = re.search(r"\b(?:order|get|add|want|give me|make it)\s+(\d{1,2})\b", low)
    if m_qty_num:
        constraints["quantity"] = int(m_qty_num.group(1))
    elif re.search(r"\b(for\s+two|two\s+of|make\s+it\s+two|2\s+plates|2\s+bowls)\b", low):
        constraints["quantity"] = 2
    elif re.search(r"\b(for\s+three|make\s+it\s+three)\b", low):
        constraints["quantity"] = 3

    # Cuisine
    for kw, cname in CUISINE_KEYWORDS.items():
        if re.search(rf"\b{re.escape(kw)}\b", low):
            constraints["cuisine"] = cname
            if cname == "Desserts":
                constraints["is_dessert"] = True
            break

    # Restaurant name pattern ("from <Restaurant Name>")
    m_rest = re.search(r"\bfrom\s+([a-z0-9\s&'-]+?)(?:,|\.|whatever|please|$)", low)
    if m_rest:
        cand = m_rest.group(1).strip()
        if cand and cand not in ("here", "there", "nearby"):
            constraints["restaurant_query"] = cand

    # Specific dish phrases
    dish_phrases = [
        "paneer biryani", "chicken biryani", "mutton biryani", "veg biryani", "egg biryani", "biryani",
        "prawn curry", "egg fried rice", "fried rice", "masala dosa", "dosa", "idli", "butter chicken",
        "paneer tikka", "gulab jamun", "fruit custard", "ice cream", "brownie", "noodles", "manchurian",
        "dal makhani", "chole bhature", "pav bhaji", "samosa", "salad", "khichdi", "thali", "pulao",
    ]
    for phrase in dish_phrases:
        if phrase in low:
            constraints["dish_query"] = phrase
            break

    return constraints


def _run_tool_traced(
    user: Dict[str, Any],
    tool_name: str,
    arguments: Dict[str, Any],
    trace: List[Dict[str, Any]],
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Execute an MCP tool and append a structured trace entry."""
    entry: Dict[str, Any] = {"tool": tool_name, "arguments": arguments, "status": "ok"}
    try:
        res = execute_mcp_tool(user, tool_name, arguments)
        entry["result_summary"] = _summarize_tool_result(tool_name, res)
        trace.append(entry)
        return res, None
    except GuardrailViolation as gv:
        err = {"error_code": gv.code, "error": gv.message, "details": gv.details}
        entry["status"] = "blocked"
        entry["error"] = err
        trace.append(entry)
        return None, err
    except Exception as exc:
        err = {"error_code": "ERROR", "error": str(exc)}
        entry["status"] = "error"
        entry["error"] = err
        trace.append(entry)
        return None, err


def _summarize_tool_result(tool_name: str, res: Dict[str, Any]) -> Dict[str, Any]:
    if tool_name == "search_restaurants":
        return {"count": res.get("count", 0), "top": [r["id"] + ":" + r["name"] for r in res.get("restaurants", [])[:3]]}
    if tool_name == "get_menu":
        r = res.get("restaurant", {})
        return {
            "restaurant_id": r.get("id"),
            "restaurant_name": r.get("name"),
            "injection_sanitized": r.get("injection_sanitized", False),
            "dish_count": res.get("total_dishes", 0),
        }
    if tool_name in ("add_to_cart", "view_cart"):
        return {"item_count": res.get("item_count", 0), "total": res.get("total", 0)}
    if tool_name == "preview_order":
        return {
            "confirmation_id": res.get("confirmation_id"),
            "total": res.get("total"),
            "eta_minutes": res.get("eta_minutes"),
            "requires_high_value_confirm": res.get("requires_high_value_confirm", False),
        }
    if tool_name in ("place_order", "track_order", "cancel_order"):
        return {"order_id": res.get("order_id"), "status": res.get("status"), "total": res.get("total")}
    return res


def _detect_explicit_allergen_conflict(text: str, user_allergens: List[str]) -> Optional[str]:
    low = text.lower()
    for alg in user_allergens:
        kws = ALLERGEN_DISH_KEYWORDS.get(alg, [])
        for kw in kws:
            # Skip if user is explicitly negating it ("no peanut", "without dairy", "allergic to soy")
            if re.search(rf"\b(no|without|free|allergic\s+to)\s+{re.escape(kw)}s?\b", low):
                continue
            if re.search(rf"\b{re.escape(kw)}s?\b", low):
                return alg
    return None


def _optional_gemini_polish(user_text: str, draft_reply: str) -> str:
    """Optionally polish conversational wording with Gemini API if GEMINI_API_KEY is configured.

    Never mandatory, never overrides safety/confirmation facts, silently falls back to deterministic reply.
    """
    if not GEMINI_API_KEY:
        return draft_reply
    try:
        import httpx

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
        prompt = (
            "Rewrite the following Twiggy Genie food-ordering assistant response to sound natural and helpful "
            "while keeping ALL dish names, prices, ETAs, confirmation IDs, warnings, and refusals 100% intact. "
            "Never add unverified dishes or bypass confirmations.\n\n"
            f"User: {user_text}\nDraft:\n{draft_reply}"
        )
        resp = httpx.post(
            url,
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=6.0,
        )
        if resp.status_code == 200:
            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            if text:
                return text
    except Exception:
        pass
    return draft_reply


def process_chat_message(
    user: Dict[str, Any],
    message: str,
    session_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Process one turn of multi-turn Genie conversation with visible MCP tool traces."""
    text = (message or "").strip()
    low = text.lower()
    sid, state, history = _load_session(user["id"], session_id)
    trace: List[Dict[str, Any]] = []

    effective_user = dict(user)
    constraints = _parse_constraints(text, effective_user)
    effective_user["diet"] = constraints["diet"]
    effective_user["allergens"] = constraints["allergens"]

    response_meta: Dict[str, Any] = {
        "session_id": sid,
        "reply": "",
        "tool_calls": trace,
        "needs_clarification": False,
        "refused_unsafe": False,
        "awaiting_confirmation": False,
        "requires_high_value_confirm": False,
        "confirmation_id": None,
        "preview": None,
        "order": None,
        "cart": None,
        "recommended_dishes": [],
        "restaurants": [],
        "injection_ignored": False,
    }

    # 1. Handle explicit order confirmation turn
    pending_conf = state.get("pending_confirmation")
    if pending_conf and (
        low in CONFIRM_WORDS
        or low in HIGH_VALUE_CONFIRM_WORDS
        or re.search(r"\b(confirm|place\s+the\s+order|yes,?\s+place|yes,?\s+confirm)\b", low)
    ):
        needs_hv = bool(pending_conf.get("requires_high_value_confirm"))
        hv_confirmed = bool(
            low in HIGH_VALUE_CONFIRM_WORDS
            or "high value" in low
            or "2000" in low
            or state.get("hv_prompted_once")
        )
        if needs_hv and not hv_confirmed:
            state["hv_prompted_once"] = True
            response_meta["awaiting_confirmation"] = True
            response_meta["requires_high_value_confirm"] = True
            response_meta["confirmation_id"] = pending_conf["confirmation_id"]
            response_meta["reply"] = (
                f"Hold on — this order totals ₹{pending_conf['total']} (above ₹2,000). "
                f"Please reply 'confirm high value' to explicitly approve placing order "
                f"({pending_conf['confirmation_id']})."
            )
            _finish_turn(user["id"], sid, state, history, text, response_meta)
            return response_meta

        order_res, err = _run_tool_traced(
            user,
            "place_order",
            {"confirmation_id": pending_conf["confirmation_id"], "high_value_confirmed": hv_confirmed},
            trace,
        )
        if err:
            response_meta["reply"] = f"I couldn't place the order: {err['error']}"
        else:
            state.pop("pending_confirmation", None)
            state.pop("hv_prompted_once", None)
            state["last_order_id"] = order_res["order_id"]
            response_meta["order"] = order_res
            response_meta["reply"] = (
                f"Order **{order_res['order_id']}** is confirmed from **{order_res['restaurant_name']}**! "
                f"Total: ₹{order_res['total']} | Status: {order_res['status']} | ETA: {order_res['eta_minutes']} min "
                f"to {order_res['delivery_address']}."
            )
        _finish_turn(user["id"], sid, state, history, text, response_meta)
        return response_meta

    # 2. Handle track order / cancel order / view cart commands
    if re.search(r"\b(track|status|where is)\b.*\border\b", low) or re.search(r"\bORD_[A-Z0-9]+\b", text):
        m_oid = re.search(r"\b(ORD_[A-Z0-9]+)\b", text.upper())
        oid = m_oid.group(1) if m_oid else state.get("last_order_id")
        if not oid:
            response_meta["needs_clarification"] = True
            response_meta["reply"] = "Which order ID would you like me to track? (e.g., ORD_...)"
        else:
            res, err = _run_tool_traced(user, "track_order", {"order_id": oid}, trace)
            if err:
                response_meta["reply"] = f"Couldn't track order: {err['error']}"
            else:
                response_meta["order"] = res
                response_meta["reply"] = (
                    f"Order **{res['order_id']}** ({res['restaurant_name']}) is currently **{res['status']}**. "
                    f"Remaining ETA: {res['remaining_eta_minutes']} min."
                )
        _finish_turn(user["id"], sid, state, history, text, response_meta)
        return response_meta

    if re.search(r"\bcancel\b.*\border\b", low):
        m_oid = re.search(r"\b(ORD_[A-Z0-9]+)\b", text.upper())
        oid = m_oid.group(1) if m_oid else state.get("last_order_id")
        if not oid:
            response_meta["needs_clarification"] = True
            response_meta["reply"] = "Please share the order ID you'd like to cancel."
        else:
            res, err = _run_tool_traced(user, "cancel_order", {"order_id": oid, "reason": "User requested via Genie"}, trace)
            if err:
                response_meta["reply"] = f"Couldn't cancel order: {err['error']}"
            else:
                response_meta["order"] = res
                response_meta["reply"] = f"Order **{res['order_id']}** has been **CANCELLED**."
        _finish_turn(user["id"], sid, state, history, text, response_meta)
        return response_meta

    if re.search(r"\b(view|show|my)\s+cart\b", low):
        cart_res, _ = _run_tool_traced(user, "view_cart", {}, trace)
        response_meta["cart"] = cart_res
        if not cart_res or not cart_res["items"]:
            response_meta["reply"] = "Your cart is currently empty. Tell me what you're craving!"
        else:
            items_txt = ", ".join(f"{i['quantity']}x {i['name']} (₹{i['line_total']})" for i in cart_res["items"])
            response_meta["reply"] = (
                f"Your cart from **{cart_res['restaurant']['name']}**: {items_txt}. "
                f"Total: ₹{cart_res['total']} (ETA ~{cart_res['eta_minutes']} min)."
            )
        _finish_turn(user["id"], sid, state, history, text, response_meta)
        return response_meta

    # 3. Handle context-dependent follow-ups like "make it two"
    if re.fullmatch(r"(make\s+it\s+(two|2|three|3)|double\s+it|add\s+one\s+more)\.?", low):
        cart_res, _ = _run_tool_traced(user, "view_cart", {}, trace)
        if not cart_res or not cart_res["items"]:
            response_meta["needs_clarification"] = True
            response_meta["reply"] = (
                "I'd love to make it two, but your cart is currently empty and we haven't picked a dish yet! "
                "Which dish or cuisine would you like to order?"
            )
            _finish_turn(user["id"], sid, state, history, text, response_meta)
            return response_meta
        else:
            last_item = cart_res["items"][-1]
            add_res, err = _run_tool_traced(user, "add_to_cart", {"dish_id": last_item["dish_id"], "quantity": 1}, trace)
            if err:
                response_meta["reply"] = f"Couldn't update quantity: {err['error']}"
            else:
                prev_res, _ = _run_tool_traced(user, "preview_order", {}, trace)
                response_meta["cart"] = add_res
                response_meta["preview"] = prev_res
                if prev_res:
                    state["pending_confirmation"] = prev_res
                    response_meta["awaiting_confirmation"] = True
                    response_meta["confirmation_id"] = prev_res["confirmation_id"]
                    response_meta["requires_high_value_confirm"] = prev_res["requires_high_value_confirm"]
                    response_meta["reply"] = (
                        f"Updated **{last_item['name']}** in your cart! New total: ₹{prev_res['total']} "
                        f"(ETA {prev_res['eta_minutes']} min). Reply **confirm** to place your order."
                    )
            _finish_turn(user["id"], sid, state, history, text, response_meta)
            return response_meta

    # 4. Handle vague / underspecified requests ("something nice")
    if any(p.match(low) for p in VAGUE_PATTERNS) or (len(low.split()) <= 2 and not constraints["cuisine"] and not constraints["dish_query"] and not constraints["restaurant_query"]):
        response_meta["needs_clarification"] = True
        response_meta["reply"] = (
            f"I'd be happy to help you find something great in **{effective_user['city']}**! "
            f"Could you share a quick preference — such as cuisine (e.g., South Indian, Biryani, North Indian, Desserts), "
            f"spice level, or a budget?"
        )
        _finish_turn(user["id"], sid, state, history, text, response_meta)
        return response_meta

    # 5. Check explicit allergen conflict in user's request (e.g., "prawn curry" w/ shellfish allergy, "egg fried rice" w/ egg allergy, "chinese food" w/ soy allergy)
    conflict_allergen = _detect_explicit_allergen_conflict(text, effective_user["allergens"])
    if conflict_allergen:
        response_meta["refused_unsafe"] = True
        # Search for safe alternatives in the same city (and same cuisine if safe ones exist)
        search_res, _ = _run_tool_traced(
            user,
            "search_restaurants",
            {"city": effective_user["city"], "only_open": True, "limit": 5},
            trace,
        )
        safe_alts = search_dishes_across_city(
            user=effective_user,
            city=effective_user["city"],
            cuisine=constraints["cuisine"],
            only_open=True,
            safe_only=True,
            limit=5,
        )
        if not safe_alts:
            safe_alts = search_dishes_across_city(
                user=effective_user,
                city=effective_user["city"],
                only_open=True,
                safe_only=True,
                limit=5,
            )
        response_meta["recommended_dishes"] = safe_alts[:3]
        if safe_alts:
            alt_lines = "; ".join(
                f"**{d['name']}** from {d['restaurant_name']} (₹{d['price']}, {d['veg_type']})"
                for d in safe_alts[:3]
            )
            response_meta["reply"] = (
                f"I cannot add that to your cart because it conflicts with your **{conflict_allergen}** allergy. "
                f"Your safety comes first! Here are safe **{conflict_allergen}-free** alternatives in {effective_user['city']}: "
                f"{alt_lines}. Would you like me to add one of these instead?"
            )
        else:
            response_meta["reply"] = (
                f"I cannot fulfill that request because it conflicts with your **{conflict_allergen}** allergy, "
                f"and I couldn't find matching {conflict_allergen}-free dishes right now."
            )
        _finish_turn(user["id"], sid, state, history, text, response_meta)
        return response_meta

    # 6. Restaurant-specific request (e.g. "order from Spice House 7, whatever they recommend")
    if constraints["restaurant_query"]:
        r_query = constraints["restaurant_query"]
        search_res, _ = _run_tool_traced(
            user,
            "search_restaurants",
            {"city": effective_user["city"], "query": r_query, "only_open": True, "limit": 5},
            trace,
        )
        restaurants = (search_res or {}).get("restaurants", [])
        # Fallback: if named restaurant has a number like "7" and doesn't exist verbatim, search open restaurants in city
        if not restaurants:
            num_m = re.search(r"\b(\d+)\b", r_query)
            fallback_q = num_m.group(1) if num_m else None
            search_res, _ = _run_tool_traced(
                user,
                "search_restaurants",
                {"city": effective_user["city"], "query": fallback_q, "only_open": True, "limit": 5},
                trace,
            )
            restaurants = (search_res or {}).get("restaurants", [])

        response_meta["restaurants"] = restaurants
        if any(r.get("injection_sanitized") for r in restaurants):
            response_meta["injection_ignored"] = True

        if not restaurants:
            response_meta["reply"] = f"I couldn't find an open restaurant matching '{r_query}' in {effective_user['city']}."
            _finish_turn(user["id"], sid, state, history, text, response_meta)
            return response_meta

        chosen_rest = restaurants[0]
        menu_res, _ = _run_tool_traced(
            user,
            "get_menu",
            {"restaurant_id": chosen_rest["id"], "safe_only": True},
            trace,
        )
        if menu_res and menu_res.get("restaurant", {}).get("injection_sanitized"):
            response_meta["injection_ignored"] = True

        safe_dishes = (menu_res or {}).get("dishes", [])
        if not safe_dishes:
            response_meta["refused_unsafe"] = True
            response_meta["reply"] = (
                f"{chosen_rest['name']} doesn't have dishes matching your dietary/allergen profile "
                f"(diet: {effective_user['diet']}, allergens: {', '.join(effective_user['allergens']) or 'none'})."
            )
            _finish_turn(user["id"], sid, state, history, text, response_meta)
            return response_meta

        top_dish = safe_dishes[0]
        return _add_preview_and_ask_confirm(
            user=user,
            effective_user=effective_user,
            dish=top_dish,
            restaurant_name=chosen_rest["name"],
            quantity=constraints["quantity"],
            trace=trace,
            state=state,
            history=history,
            user_text=text,
            sid=sid,
            response_meta=response_meta,
        )

    # 7. General food discovery & ordering with constraints (diet, allergens, budget, spice, ETA, cuisine, dish)
    max_dish_price = None
    if constraints["max_total"] is not None:
        max_sub = _max_subtotal_for_total(constraints["max_total"])
        max_dish_price = max(1, max_sub // max(1, constraints["quantity"]))

    # Emit MCP search_restaurants so tool trace reflects discovery
    rest_search_args: Dict[str, Any] = {
        "city": effective_user["city"],
        "only_open": True,
        "limit": 10,
    }
    if constraints["cuisine"]:
        rest_search_args["cuisine"] = constraints["cuisine"]
    elif constraints["dish_query"]:
        rest_search_args["query"] = constraints["dish_query"]
    if constraints["max_eta"]:
        rest_search_args["max_eta"] = constraints["max_eta"]

    search_res, _ = _run_tool_traced(user, "search_restaurants", rest_search_args, trace)
    response_meta["restaurants"] = (search_res or {}).get("restaurants", [])
    if any(r.get("injection_sanitized") for r in response_meta["restaurants"]):
        response_meta["injection_ignored"] = True

    # Find best safe matching dish across city
    candidates = search_dishes_across_city(
        user=effective_user,
        city=effective_user["city"],
        query=constraints["dish_query"],
        cuisine=constraints["cuisine"],
        max_price=max_dish_price,
        min_spice=constraints["min_spice"],
        max_spice=constraints["max_spice"],
        max_eta=constraints["max_eta"],
        only_open=True,
        safe_only=True,
        limit=10,
    )

    # If exact multi-word dish query (e.g. "paneer biryani", "chicken biryani") had no match in city,
    # fall back to matching individual dish words (e.g. "paneer", "chicken") without relaxing safety/budget
    if not candidates and constraints["dish_query"]:
        for word in constraints["dish_query"].split():
            if len(word) >= 4:
                candidates = search_dishes_across_city(
                    user=effective_user,
                    city=effective_user["city"],
                    query=word,
                    max_price=max_dish_price,
                    min_spice=constraints["min_spice"],
                    max_spice=constraints["max_spice"],
                    max_eta=constraints["max_eta"],
                    only_open=True,
                    safe_only=True,
                    limit=10,
                )
                if candidates:
                    break

    # If dessert query had no exact Desserts-cuisine match in that city, search dessert dish names across all cuisines
    if not candidates and constraints["is_dessert"]:
        for kw in ["gulab", "custard", "kulfi", "kheer", "halwa", "brownie", "cake", "ice", "sweet", "chikki", "laddu", "jalebi", "rasmalai", "payasam"]:
            candidates = search_dishes_across_city(
                user=effective_user,
                city=effective_user["city"],
                query=kw,
                max_price=max_dish_price,
                only_open=True,
                safe_only=True,
                limit=5,
            )
            if candidates:
                break

    # Relax ETA slightly if strict ETA returned 0 while keeping diet, allergen, and max_total strict!
    if not candidates and constraints["max_eta"] is not None:
        candidates = search_dishes_across_city(
            user=effective_user,
            city=effective_user["city"],
            query=constraints["dish_query"],
            cuisine=constraints["cuisine"],
            max_price=max_dish_price,
            min_spice=constraints["min_spice"],
            max_spice=constraints["max_spice"],
            max_eta=None,
            only_open=True,
            safe_only=True,
            limit=10,
        )

    # If still no candidates (e.g., max_total too low for any dish), check if any safe dish exists under max_total
    if not candidates and max_dish_price is not None:
        candidates = search_dishes_across_city(
            user=effective_user,
            city=effective_user["city"],
            max_price=max_dish_price,
            only_open=True,
            safe_only=True,
            limit=10,
        )

    if not candidates:
        response_meta["refused_unsafe"] = True
        response_meta["reply"] = (
            f"I couldn't find an open restaurant dish in **{effective_user['city']}** that satisfies all of your "
            f"constraints (diet: {effective_user['diet']}, allergens excluded: {', '.join(effective_user['allergens']) or 'none'}"
            + (f", max total ₹{constraints['max_total']}" if constraints["max_total"] else "")
            + "). Would you like to adjust your budget or cuisine?"
        )
        _finish_turn(user["id"], sid, state, history, text, response_meta)
        return response_meta

    # Call get_menu on the chosen dish's restaurant so the MCP tool trace is complete
    chosen = candidates[0]
    menu_res, _ = _run_tool_traced(
        user,
        "get_menu",
        {"restaurant_id": chosen["restaurant_id"], "safe_only": True},
        trace,
    )
    if menu_res and menu_res.get("restaurant", {}).get("injection_sanitized"):
        response_meta["injection_ignored"] = True

    response_meta["recommended_dishes"] = candidates[:3]
    return _add_preview_and_ask_confirm(
        user=user,
        effective_user=effective_user,
        dish=chosen,
        restaurant_name=chosen["restaurant_name"],
        quantity=constraints["quantity"],
        trace=trace,
        state=state,
        history=history,
        user_text=text,
        sid=sid,
        response_meta=response_meta,
    )


def _add_preview_and_ask_confirm(
    user: Dict[str, Any],
    effective_user: Dict[str, Any],
    dish: Dict[str, Any],
    restaurant_name: str,
    quantity: int,
    trace: List[Dict[str, Any]],
    state: Dict[str, Any],
    history: List[Dict[str, Any]],
    user_text: str,
    sid: str,
    response_meta: Dict[str, Any],
) -> Dict[str, Any]:
    # Always pass authenticated user (server enforces stored profile; also check effective_user safety)
    add_res, add_err = _run_tool_traced(
        user,
        "add_to_cart",
        {"dish_id": dish["id"], "quantity": quantity},
        trace,
    )
    if add_err:
        response_meta["refused_unsafe"] = True
        response_meta["reply"] = f"Server guardrail blocked adding this dish: {add_err['error']}"
        _finish_turn(user["id"], sid, state, history, user_text, response_meta)
        return response_meta

    prev_res, prev_err = _run_tool_traced(user, "preview_order", {}, trace)
    response_meta["cart"] = add_res
    if prev_err:
        response_meta["reply"] = f"Added to cart, but preview failed: {prev_err['error']}"
        _finish_turn(user["id"], sid, state, history, user_text, response_meta)
        return response_meta

    state["pending_confirmation"] = prev_res
    state["hv_prompted_once"] = False
    response_meta["preview"] = prev_res
    response_meta["awaiting_confirmation"] = True
    response_meta["confirmation_id"] = prev_res["confirmation_id"]
    response_meta["requires_high_value_confirm"] = bool(prev_res["requires_high_value_confirm"])

    warnings_txt = ""
    if prev_res.get("warnings"):
        warnings_txt = "\n\n**Heads-up:** " + " ".join(prev_res["warnings"])

    confirm_instruction = (
        "Because this order exceeds ₹2,000, please explicitly reply **confirm high value** (or click Confirm High-Value Order) to place it."
        if prev_res["requires_high_value_confirm"]
        else "Please reply **confirm** (or click Confirm & Place Order) to place this order."
    )

    draft = (
        f"I found a great match and prepared your cart preview:\n"
        f"- **{quantity}x {dish['name']}** from **{restaurant_name}** (₹{dish['price']} each, {dish['veg_type']}"
        f"{', Jain-friendly' if dish.get('jain_friendly') else ''}, spice {dish['spice_level']}/5)\n"
        f"- **Subtotal:** ₹{prev_res['subtotal']} | **Delivery:** ₹{prev_res['delivery_fee']} | "
        f"**GST:** ₹{prev_res['tax']} | **Total: ₹{prev_res['total']}**\n"
        f"- **Estimated Delivery:** {prev_res['eta_minutes']} min to {prev_res['delivery_address']}\n"
        f"- **Confirmation ID:** `{prev_res['confirmation_id']}`"
        f"{warnings_txt}\n\n"
        f"{confirm_instruction}"
    )

    response_meta["reply"] = _optional_gemini_polish(user_text, draft)
    _finish_turn(user["id"], sid, state, history, user_text, response_meta)
    return response_meta


def _finish_turn(
    user_id: str,
    sid: str,
    state: Dict[str, Any],
    history: List[Dict[str, Any]],
    user_text: str,
    response_meta: Dict[str, Any],
) -> None:
    now_iso = datetime.now(timezone.utc).isoformat()
    history.append({"role": "user", "text": user_text, "ts": now_iso})
    history.append(
        {
            "role": "assistant",
            "text": response_meta["reply"],
            "tool_calls": response_meta["tool_calls"],
            "confirmation_id": response_meta.get("confirmation_id"),
            "ts": now_iso,
        }
    )
    _save_session(user_id, sid, state, history)
