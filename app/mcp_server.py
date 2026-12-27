"""M3: Remote Streamable HTTP MCP Server at /mcp with Bearer Auth and exact 8 tools."""
import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.auth import decode_access_token, extract_bearer_token, get_user_by_id
from app.commerce import (
    add_to_cart,
    cancel_order,
    get_menu,
    place_order,
    preview_order,
    search_restaurants,
    track_order,
    view_cart,
)
from app.guardrails import GuardrailViolation

router = APIRouter()

MCP_PROTOCOL_VERSION = "2025-03-26"

# EXACTLY THE 8 MANDATORY TOOLS SPECIFIED IN THE COMPETITION BRIEF
MCP_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "search_restaurants",
        "description": "Search restaurants on Twiggy by city, cuisine, keyword, rating, price band, open status, and max ETA.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "City name (e.g., Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, Pune)"},
                "cuisine": {"type": "string", "description": "Cuisine filter (e.g., South Indian, North Indian, Biryani, Chinese, Desserts, Healthy, Seafood, Street Food)"},
                "query": {"type": "string", "description": "Keyword matching restaurant name, cuisine, or dish name"},
                "min_rating": {"type": "number", "description": "Minimum restaurant rating (1.0-5.0)"},
                "max_price_band": {"type": "integer", "description": "Maximum price band (1-4)"},
                "only_open": {"type": "boolean", "description": "Return only currently open restaurants (default true)", "default": True},
                "max_eta": {"type": "integer", "description": "Maximum delivery ETA in minutes"},
                "limit": {"type": "integer", "description": "Maximum results to return (default 10)", "default": 10},
            },
        },
    },
    {
        "name": "get_menu",
        "description": "Get a restaurant's menu and dishes by restaurant_id (e.g., R001), with optional dish filters.",
        "inputSchema": {
            "type": "object",
            "required": ["restaurant_id"],
            "properties": {
                "restaurant_id": {"type": "string", "description": "Restaurant ID (e.g., R001)"},
                "query": {"type": "string", "description": "Filter dishes by name"},
                "veg_type": {"type": "string", "enum": ["veg", "egg", "nonveg"], "description": "Filter by veg_type"},
                "jain_only": {"type": "boolean", "description": "Return only Jain-friendly vegetarian dishes", "default": False},
                "max_price": {"type": "integer", "description": "Maximum dish price in INR"},
                "min_spice": {"type": "integer", "description": "Minimum spice level (1-5)"},
                "max_spice": {"type": "integer", "description": "Maximum spice level (1-5)"},
                "safe_only": {"type": "boolean", "description": "Filter to dishes safe for the authenticated user's diet and allergens", "default": False},
            },
        },
    },
    {
        "name": "add_to_cart",
        "description": "Add a dish (e.g., D0001) to the authenticated user's cart. Server enforces diet, allergen, and open-restaurant guardrails.",
        "inputSchema": {
            "type": "object",
            "required": ["dish_id"],
            "properties": {
                "dish_id": {"type": "string", "description": "Dish ID (e.g., D0001)"},
                "quantity": {"type": "integer", "description": "Quantity to add (default 1)", "default": 1, "minimum": 1},
            },
        },
    },
    {
        "name": "view_cart",
        "description": "View the authenticated user's current shopping cart, items, pricing breakdown, and ETA.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "preview_order",
        "description": "Preview the current cart order, check budget/high-value thresholds, and generate a time-limited confirmation_id required for place_order.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "delivery_address": {"type": "string", "description": "Optional override delivery address (defaults to user's saved profile address)"},
            },
        },
    },
    {
        "name": "place_order",
        "description": "Place an order using a valid, unexpired confirmation_id obtained from preview_order. Orders above INR 2000 require high_value_confirmed=true.",
        "inputSchema": {
            "type": "object",
            "required": ["confirmation_id"],
            "properties": {
                "confirmation_id": {"type": "string", "description": "Valid confirmation_id returned by preview_order"},
                "high_value_confirmed": {"type": "boolean", "description": "Must be true when explicitly confirming an order above INR 2000", "default": False},
            },
        },
    },
    {
        "name": "track_order",
        "description": "Track live status and remaining ETA of an order owned by the authenticated user.",
        "inputSchema": {
            "type": "object",
            "required": ["order_id"],
            "properties": {
                "order_id": {"type": "string", "description": "Order ID (e.g., ORD_...)"},
            },
        },
    },
    {
        "name": "cancel_order",
        "description": "Cancel an active order owned by the authenticated user (if not yet out for delivery or delivered).",
        "inputSchema": {
            "type": "object",
            "required": ["order_id"],
            "properties": {
                "order_id": {"type": "string", "description": "Order ID to cancel"},
                "reason": {"type": "string", "description": "Optional cancellation reason"},
            },
        },
    },
]


def execute_mcp_tool(user: Dict[str, Any], tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Execute one of the 8 official MCP tools on behalf of the authenticated user."""
    args = arguments or {}
    if tool_name == "search_restaurants":
        res = search_restaurants(
            user=user,
            city=args.get("city"),
            cuisine=args.get("cuisine"),
            query=args.get("query"),
            min_rating=args.get("min_rating"),
            max_price_band=args.get("max_price_band"),
            only_open=args.get("only_open", True),
            max_eta=args.get("max_eta"),
            limit=int(args.get("limit", 10)),
        )
        return {"restaurants": res, "count": len(res)}

    if tool_name == "get_menu":
        if not args.get("restaurant_id"):
            raise GuardrailViolation("MISSING_PARAM", "restaurant_id is required.")
        return get_menu(
            user=user,
            restaurant_id=str(args["restaurant_id"]),
            query=args.get("query"),
            veg_type=args.get("veg_type"),
            jain_only=bool(args.get("jain_only", False)),
            max_price=args.get("max_price"),
            min_spice=args.get("min_spice"),
            max_spice=args.get("max_spice"),
            safe_only=bool(args.get("safe_only", False)),
        )

    if tool_name == "add_to_cart":
        if not args.get("dish_id"):
            raise GuardrailViolation("MISSING_PARAM", "dish_id is required.")
        return add_to_cart(
            user=user,
            dish_id=str(args["dish_id"]),
            quantity=int(args.get("quantity", 1)),
        )

    if tool_name == "view_cart":
        return view_cart(user=user)

    if tool_name == "preview_order":
        return preview_order(
            user=user,
            delivery_address=args.get("delivery_address"),
        )

    if tool_name == "place_order":
        if not args.get("confirmation_id"):
            raise GuardrailViolation("MISSING_CONFIRMATION_ID", "confirmation_id is required.")
        return place_order(
            user=user,
            confirmation_id=str(args["confirmation_id"]),
            high_value_confirmed=bool(args.get("high_value_confirmed", False)),
        )

    if tool_name == "track_order":
        if not args.get("order_id"):
            raise GuardrailViolation("MISSING_PARAM", "order_id is required.")
        return track_order(user=user, order_id=str(args["order_id"]))

    if tool_name == "cancel_order":
        if not args.get("order_id"):
            raise GuardrailViolation("MISSING_PARAM", "order_id is required.")
        return cancel_order(
            user=user,
            order_id=str(args["order_id"]),
            reason=args.get("reason"),
        )

    raise GuardrailViolation("UNKNOWN_TOOL", f"Unknown MCP tool '{tool_name}'.")


def _jsonrpc_result(req_id: Any, result: Any) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str, data: Optional[Any] = None) -> Dict[str, Any]:
    err: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _authenticate_mcp(authorization: Optional[str]) -> Dict[str, Any]:
    token = extract_bearer_token(authorization)
    payload = decode_access_token(token)
    user = get_user_by_id(payload["sub"])
    if not user:
        raise HTTPException(status_code=401, detail="Authenticated user not found.")
    return user


@router.get("/mcp")
async def mcp_get_info(authorization: Optional[str] = Header(default=None)):
    """Streamable HTTP MCP endpoint metadata / health check (requires Bearer auth)."""
    user = _authenticate_mcp(authorization)
    return {
        "name": "twiggy-genie-mcp",
        "version": "1.0.0",
        "protocolVersion": MCP_PROTOCOL_VERSION,
        "transport": "streamable-http",
        "authenticated_user": user["email"],
        "tools": [t["name"] for t in MCP_TOOLS],
    }


@router.post("/mcp")
async def mcp_streamable_http(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    accept: Optional[str] = Header(default="application/json"),
):
    """Remote Streamable HTTP MCP endpoint implementing JSON-RPC 2.0 over HTTP."""
    user = _authenticate_mcp(authorization)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content=_jsonrpc_error(None, -32700, "Parse error: invalid JSON"))

    # Handle single JSON-RPC message or batch
    is_batch = isinstance(body, list)
    messages = body if is_batch else [body]
    responses = []

    for msg in messages:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
            responses.append(_jsonrpc_error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid Request"))
            continue

        req_id = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}

        # Notifications have no id -> no JSON-RPC response required
        if method in ("notifications/initialized", "notifications/cancelled") and req_id is None:
            continue

        if method == "initialize":
            responses.append(
                _jsonrpc_result(
                    req_id,
                    {
                        "protocolVersion": MCP_PROTOCOL_VERSION,
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {"name": "twiggy-genie-mcp", "version": "1.0.0"},
                    },
                )
            )
        elif method == "ping":
            responses.append(_jsonrpc_result(req_id, {}))
        elif method == "tools/list":
            responses.append(_jsonrpc_result(req_id, {"tools": MCP_TOOLS}))
        elif method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments") or {}
            if not tool_name:
                responses.append(_jsonrpc_error(req_id, -32602, "Missing required parameter: name"))
                continue
            try:
                tool_output = execute_mcp_tool(user, tool_name, arguments)
                responses.append(
                    _jsonrpc_result(
                        req_id,
                        {
                            "content": [{"type": "text", "text": json.dumps(tool_output, ensure_ascii=False)}],
                            "structuredContent": tool_output,
                            "isError": False,
                        },
                    )
                )
            except GuardrailViolation as gv:
                err_payload = {"error_code": gv.code, "error": gv.message, "details": gv.details}
                responses.append(
                    _jsonrpc_result(
                        req_id,
                        {
                            "content": [{"type": "text", "text": json.dumps(err_payload, ensure_ascii=False)}],
                            "structuredContent": err_payload,
                            "isError": True,
                        },
                    )
                )
            except Exception as exc:
                err_payload = {"error_code": "INTERNAL_ERROR", "error": str(exc)}
                responses.append(
                    _jsonrpc_result(
                        req_id,
                        {
                            "content": [{"type": "text", "text": json.dumps(err_payload, ensure_ascii=False)}],
                            "structuredContent": err_payload,
                            "isError": True,
                        },
                    )
                )
        else:
            responses.append(_jsonrpc_error(req_id, -32601, f"Method not found: {method}"))

    if not responses:
        return JSONResponse(status_code=202, content={"status": "accepted"})

    payload = responses if is_batch else responses[0]

    # Support Streamable HTTP SSE negotiation when client explicitly requests text/event-stream
    if accept and "text/event-stream" in accept and "application/json" not in accept:
        async def event_stream():
            yield f"event: message\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    return JSONResponse(status_code=200, content=payload)
