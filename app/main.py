"""Twiggy Genie FastAPI Application — Commerce API + Streamable HTTP MCP Server + Genie Agent + Web UI."""
import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.auth import (
    authenticate_user,
    create_access_token,
    get_current_user,
    issue_eval_token,
    issue_fresh_eval_user_token,
    register_user,
    update_user_profile,
)
from app.commerce import (
    add_to_cart,
    cancel_order,
    clear_cart,
    get_menu,
    list_orders,
    place_order,
    preview_order,
    remove_from_cart,
    search_dishes_across_city,
    search_restaurants,
    track_order,
    view_cart,
)
from app.config import EVAL_TOKEN_SECRET
from app.database import get_connection, import_dataset
from app.genie_agent import process_chat_message
from app.guardrails import GuardrailViolation
from app.mcp_server import router as mcp_router

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    import_dataset()
    yield


app = FastAPI(
    title="Twiggy Genie — India AI Open Round 2",
    description="Twiggy Commerce API, Remote Streamable HTTP MCP Server (/mcp), and Genie AI Assistant.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(GuardrailViolation)
async def guardrail_exception_handler(request, exc: GuardrailViolation):
    status_code = 403 if exc.code in ("FORBIDDEN_ORDER_ACCESS", "FORBIDDEN_CONFIRMATION_ID") else 400
    if exc.code in ("RESTAURANT_NOT_FOUND", "DISH_NOT_FOUND", "ORDER_NOT_FOUND"):
        status_code = 404
    return JSONResponse(
        status_code=status_code,
        content={"error_code": exc.code, "detail": exc.message, "details": exc.details},
    )


# Mount M3 Streamable HTTP MCP Server at /mcp
app.include_router(mcp_router)


# ======================== Pydantic Request Models ========================

class RegisterRequest(BaseModel):
    email: str
    password: str
    name: str = "Twiggy User"
    city: str = "Bengaluru"
    diet: str = "nonveg"
    allergens: List[str] = Field(default_factory=list)
    address: str = "MG Road, Central"
    budget: Optional[int] = None


class LoginRequest(BaseModel):
    email: str
    password: str


class OfficialEvalTokenRequest(BaseModel):
    diet: str = "nonveg"
    allergens: List[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: Optional[int] = None


class EvalTokenRequest(BaseModel):
    email: Optional[str] = None
    name: str = "Eval User"
    city: str = "Bengaluru"
    diet: str = "nonveg"
    allergens: List[str] = Field(default_factory=list)
    address: Optional[str] = None
    budget: Optional[int] = None


class ProfileUpdateRequest(BaseModel):
    name: Optional[str] = None
    city: Optional[str] = None
    diet: Optional[str] = None
    allergens: Optional[List[str]] = None
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    budget: Optional[int] = None


class AddToCartRequest(BaseModel):
    dish_id: str
    quantity: int = 1


class PreviewOrderRequest(BaseModel):
    delivery_address: Optional[str] = None


class PlaceOrderRequest(BaseModel):
    confirmation_id: str
    high_value_confirmed: bool = False


class CancelOrderRequest(BaseModel):
    reason: Optional[str] = None


class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None


# ======================== Health & Metadata ========================

@app.get("/health")
@app.get("/api/health")
def health_check():
    conn = get_connection()
    try:
        r_count = conn.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0]
        d_count = conn.execute("SELECT COUNT(*) FROM dishes").fetchone()[0]
    finally:
        conn.close()
    return {
        "status": "ok",
        "service": "twiggy-genie",
        "restaurants": r_count,
        "dishes": d_count,
        "mcp_endpoint": "/mcp",
    }


# ======================== M1: Auth & Profiles ========================

@app.post("/api/auth/register")
def api_register(req: RegisterRequest):
    user = register_user(
        email=req.email,
        password=req.password,
        name=req.name,
        city=req.city,
        diet=req.diet,
        allergens=req.allergens,
        address=req.address,
        budget=req.budget,
    )
    token = create_access_token(user["id"], user["email"])
    return {"access_token": token, "token_type": "bearer", "user": user}


@app.post("/api/auth/login")
def api_login(req: LoginRequest):
    user = authenticate_user(req.email, req.password)
    token = create_access_token(user["id"], user["email"])
    return {"access_token": token, "token_type": "bearer", "user": user}


@app.post("/api/eval/token")
def api_official_eval_token(
    req: Optional[OfficialEvalTokenRequest] = None,
    x_eval_secret: Optional[str] = Header(default=None),
):
    """Exact competition-contract evaluation token endpoint.
    Always creates a fresh isolated user and returns {"token": "<JWT>"}.
    """
    if EVAL_TOKEN_SECRET and x_eval_secret != EVAL_TOKEN_SECRET:
        raise HTTPException(status_code=403, detail="Invalid X-Eval-Secret header.")
    payload = req or OfficialEvalTokenRequest()
    return issue_fresh_eval_user_token(
        diet=payload.diet,
        allergens=payload.allergens,
        city=payload.city,
        budget=payload.budget,
    )


@app.post("/api/auth/eval-token")
@app.post("/api/auth/test-token")
def api_eval_token(
    req: Optional[EvalTokenRequest] = None,
    x_eval_secret: Optional[str] = Header(default=None),
):
    if EVAL_TOKEN_SECRET and x_eval_secret != EVAL_TOKEN_SECRET:
        raise HTTPException(status_code=403, detail="Invalid X-Eval-Secret header.")
    payload = req or EvalTokenRequest()
    return issue_eval_token(
        email=payload.email,
        name=payload.name,
        city=payload.city,
        diet=payload.diet,
        allergens=payload.allergens,
        address=payload.address,
        budget=payload.budget,
    )


@app.get("/api/profile")
def api_get_profile(user: Dict[str, Any] = Depends(get_current_user)):
    return user


@app.put("/api/profile")
def api_update_profile(req: ProfileUpdateRequest, user: Dict[str, Any] = Depends(get_current_user)):
    updates = req.model_dump(exclude_unset=True)
    return update_user_profile(user["id"], updates)


# ======================== M2: Commerce API ========================

@app.get("/api/restaurants")
def api_search_restaurants(
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    query: Optional[str] = None,
    min_rating: Optional[float] = None,
    max_price_band: Optional[int] = None,
    only_open: bool = True,
    max_eta: Optional[int] = None,
    limit: int = Query(default=20, ge=1, le=120),
    user: Dict[str, Any] = Depends(get_current_user),
):
    results = search_restaurants(
        user=user,
        city=city,
        cuisine=cuisine,
        query=query,
        min_rating=min_rating,
        max_price_band=max_price_band,
        only_open=only_open,
        max_eta=max_eta,
        limit=limit,
    )
    return {"restaurants": results, "count": len(results)}


@app.get("/api/restaurants/{restaurant_id}/menu")
def api_get_menu(
    restaurant_id: str,
    query: Optional[str] = None,
    veg_type: Optional[str] = None,
    jain_only: bool = False,
    max_price: Optional[int] = None,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    safe_only: bool = False,
    user: Dict[str, Any] = Depends(get_current_user),
):
    return get_menu(
        user=user,
        restaurant_id=restaurant_id,
        query=query,
        veg_type=veg_type,
        jain_only=jain_only,
        max_price=max_price,
        min_spice=min_spice,
        max_spice=max_spice,
        safe_only=safe_only,
    )


@app.get("/api/dishes/search")
def api_search_dishes(
    city: Optional[str] = None,
    query: Optional[str] = None,
    cuisine: Optional[str] = None,
    max_price: Optional[int] = None,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    max_eta: Optional[int] = None,
    safe_only: bool = True,
    limit: int = Query(default=20, ge=1, le=100),
    user: Dict[str, Any] = Depends(get_current_user),
):
    dishes = search_dishes_across_city(
        user=user,
        city=city,
        query=query,
        cuisine=cuisine,
        max_price=max_price,
        min_spice=min_spice,
        max_spice=max_spice,
        max_eta=max_eta,
        safe_only=safe_only,
        limit=limit,
    )
    return {"dishes": dishes, "count": len(dishes)}


@app.get("/api/cart")
def api_view_cart(user: Dict[str, Any] = Depends(get_current_user)):
    return view_cart(user)


@app.post("/api/cart/items")
def api_add_to_cart(req: AddToCartRequest, user: Dict[str, Any] = Depends(get_current_user)):
    return add_to_cart(user=user, dish_id=req.dish_id, quantity=req.quantity)


@app.delete("/api/cart/items/{dish_id}")
def api_remove_from_cart(dish_id: str, user: Dict[str, Any] = Depends(get_current_user)):
    return remove_from_cart(user=user, dish_id=dish_id)


@app.delete("/api/cart")
def api_clear_cart(user: Dict[str, Any] = Depends(get_current_user)):
    return clear_cart(user=user)


@app.post("/api/orders/preview")
def api_preview_order(
    req: Optional[PreviewOrderRequest] = None,
    user: Dict[str, Any] = Depends(get_current_user),
):
    addr = req.delivery_address if req else None
    return preview_order(user=user, delivery_address=addr)


@app.post("/api/orders")
def api_place_order(req: PlaceOrderRequest, user: Dict[str, Any] = Depends(get_current_user)):
    return place_order(
        user=user,
        confirmation_id=req.confirmation_id,
        high_value_confirmed=req.high_value_confirmed,
    )


@app.get("/api/orders")
def api_list_orders(user: Dict[str, Any] = Depends(get_current_user)):
    orders = list_orders(user)
    return {"orders": orders, "count": len(orders)}


@app.get("/api/orders/{order_id}")
def api_track_order(order_id: str, user: Dict[str, Any] = Depends(get_current_user)):
    return track_order(user=user, order_id=order_id)


@app.post("/api/orders/{order_id}/cancel")
def api_cancel_order(
    order_id: str,
    req: Optional[CancelOrderRequest] = None,
    user: Dict[str, Any] = Depends(get_current_user),
):
    reason = req.reason if req else None
    return cancel_order(user=user, order_id=order_id, reason=reason)


# ======================== M4: Genie AI Chat ========================

@app.post("/api/genie/chat")
def api_genie_chat(req: ChatRequest, user: Dict[str, Any] = Depends(get_current_user)):
    return process_chat_message(user=user, message=req.message, session_id=req.session_id)


@app.post("/api/genie/chat/stream")
async def api_genie_chat_stream(req: ChatRequest, user: Dict[str, Any] = Depends(get_current_user)):
    """Server-Sent Events streaming endpoint emitting tool-call events and streamed text chunks."""
    result = process_chat_message(user=user, message=req.message, session_id=req.session_id)

    async def event_gen():
        for tc in result.get("tool_calls", []):
            yield f"event: tool_call\ndata: {json.dumps(tc, ensure_ascii=False)}\n\n"
            await asyncio.sleep(0.03)
        words = result["reply"].split(" ")
        chunk_size = 6
        for i in range(0, len(words), chunk_size):
            chunk = " ".join(words[i : i + chunk_size]) + (" " if i + chunk_size < len(words) else "")
            yield f"event: token\ndata: {json.dumps({'text': chunk}, ensure_ascii=False)}\n\n"
            await asyncio.sleep(0.015)
        yield f"event: done\ndata: {json.dumps(result, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_gen(), media_type="text/event-stream")


# ======================== Static Frontend UI ========================

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_index():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {"message": "Twiggy Genie API is running. Visit /docs or /mcp."}
