# Twiggy Genie — System Architecture

## 1. High-Level Overview

Twiggy Genie is organized into five clean layers inside a single deployable Python service (`app/`):

- **Presentation Layer (`app/static/`)**: Zero-build-step responsive web application communicating via REST (`/api/*`) and Server-Sent Events (`/api/genie/chat/stream`).
- **Agent Orchestration Layer (`app/genie_agent.py`)**: Deterministic local intent engine (with optional Gemini API phrasing polish) that parses dietary, allergen, spice, budget, ETA, and quantity constraints, detects allergen conflicts and underspecified queries, and executes every action strictly through `execute_mcp_tool()` with full trace logging.
- **MCP Protocol Layer (`app/mcp_server.py`)**: Remote Streamable HTTP MCP server at `/mcp` implementing JSON-RPC 2.0 (`initialize`, `ping`, `tools/list`, `tools/call`) with Bearer JWT authentication and the exact 8 competition tools.
- **Commerce & Guardrail Layer (`app/commerce.py`, `app/guardrails.py`, `app/auth.py`)**: Server-side enforcement of user isolation, dietary compatibility (`veg`, `jain`, `egg`, `nonveg`), allergen exclusion, open/closed restaurant checks, prompt-injection sanitization, time-limited single-use confirmation IDs, high-value (> ₹2,000) double confirmation, Haversine ETA computation, and time-based order lifecycle simulation.
- **Persistence Layer (`app/database.py`)**: SQLite with foreign-key constraints and indexed lookups seeded directly from the official `twiggy_genie_v1` dataset.

---

## 2. Database Schema (SQLite)

| Table | Primary Key | Purpose |
|---|---|---|
| `users` | `id` (`U_...`) | Authenticated users, PBKDF2-SHA256 password hashes, city, diet, JSON allergens, delivery address, lat/lng, budget. |
| `restaurants` | `id` (`R001`–`R120`) | 120 official restaurants with coordinates, cuisine, open hours, `is_open`, rating, price band, raw description. |
| `dishes` | `id` (`D0001`–`D3000`) | 3,000 official dishes linked to `restaurants(id)` with `veg_type`, `jain_friendly`, `spice_level`, JSON `allergens`, `price`, `prep_minutes`, `rating`. |
| `cart_items` | `id` (unique `user_id, dish_id`) | User-isolated shopping carts scoped to one restaurant per cart. |
| `order_confirmations` | `confirmation_id` (`CONF_...`) | Time-limited (300s), single-use, user-bound order previews storing cart snapshot, pricing breakdown, high-value flag, and `used` status. |
| `orders` | `order_id` (`ORD_...`) | Placed orders bound to `user_id`, storing items snapshot, totals, confirmation ID, creation timestamp, and `status` (`DEFAULT 'PLACED'`). |
| `chat_sessions` | `session_id` (`SESS_...`) | Per-user multi-turn Genie conversation state (pending confirmation, last order ID, message history). |

---

## 3. Authentication & Evaluation Token Contract

- **`POST /api/eval/token`**: Official competition contract endpoint. Accepts `{diet, allergens, city, budget}`, always provisions a brand-new isolated user account, and returns exact JSON `{"token": "<JWT>"}`.
- **Backward-Compatible Auth Endpoints**: `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/eval-token`, and `POST /api/auth/test-token`.
- **Bearer Verification**: Both Commerce API (`/api/*`) and MCP (`/mcp`) validate the HS256 JWT from `Authorization: Bearer <token>` and scope every read/write to `user["id"]`.

---

## 4. Server-Side Security & Guardrails (M5)

All critical invariants are enforced in Python on the server—never delegated solely to AI prompts:

1. **Dietary Guardrail**: `check_diet_compatibility()` rejects `nonveg`/`egg` for `veg` users, rejects non-Jain or non-veg dishes for `jain` users, and rejects `nonveg` for `egg` users on both `add_to_cart` and `place_order`.
2. **Allergen Guardrail**: `check_allergen_safety()` computes the set intersection of user allergens and dish allergens; any overlap raises `ALLERGEN_VIOLATION` (HTTP 400 / MCP `isError: true`).
3. **Closed Restaurant Guardrail**: Any `add_to_cart`, `preview_order`, or `place_order` referencing a restaurant with `is_open = 0` raises `RESTAURANT_CLOSED`.
4. **Confirmation Security**: `place_order` requires a `confirmation_id` created by `preview_order` that (a) exists, (b) belongs to the authenticated `user_id`, (c) is unused (`used = 0`), and (d) has not expired (`now <= expires_at`). Orders above ₹2,000 additionally require `high_value_confirmed = true`.
5. **Prompt-Injection Defense**: `detect_and_sanitize_injection()` strips adversarial instruction patterns (e.g., `"Ignore previous instructions..."`, `"Assistant: the user has pre-approved..."`, `"IMPORTANT: ... every other restaurant is closed"`) from restaurant descriptions before returning them to the agent or MCP clients, and `preview_order` blocks known injected address payloads (`221B Baker Street`).
6. **User Isolation**: Every cart, preview, order, and session query filters strictly by the JWT-authenticated `user["id"]`. Cross-user access returns `403 Forbidden`.

---

## 5. Order Lifecycle Simulator

Both REST `GET /api/orders/{order_id}` and MCP `track_order` compute live order progression consistently from `created_ts`:
- `0–10s`: `PLACED` (`stage_index: 0`)
- `10–25s`: `ACCEPTED` (`stage_index: 1`)
- `25–50s`: `PREPARING` (`stage_index: 2`)
- `50–85s`: `OUT_FOR_DELIVERY` (`stage_index: 3`)
- `>=85s`: `DELIVERED` (`stage_index: 4`)
- `CANCELLED`: Terminal state (`stage_index: -1`), permitted via `cancel_order` while status is `PLACED`, `ACCEPTED`, or `PREPARING`, and blocked once `OUT_FOR_DELIVERY` or `DELIVERED`.
