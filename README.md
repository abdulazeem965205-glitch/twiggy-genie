# Twiggy Genie — Order Food From Any AI Assistant Over MCP

**India AI Open Round 2 — AI Engineer (Build)**

Twiggy Genie integrates three components in a single, zero-paid-dependency FastAPI + SQLite application:
1. **Twiggy Commerce API** (`/api/*`): Official competition dataset (120 restaurants, 3,000 dishes, exact IDs `R001`–`R120`, `D0001`–`D3000`), Haversine ETA calculation, restaurant open/closed enforcement, isolated carts, and a live 5-stage order lifecycle simulator (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`, plus `CANCELLED`).
2. **Remote Streamable HTTP MCP Server** (`/mcp`): JSON-RPC 2.0 over HTTP (with SSE negotiation), Bearer token authentication, and the exact 8 mandatory tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`).
3. **Genie AI Web Application** (`/`): Responsive UI with authentication, SSE-streamed AI chat, visible MCP tool-call traces, restaurant/menu browser, live cart sidebar, explicit order confirmation modal, live order tracker, and dietary/allergen profile controls. Works 100% locally with a deterministic intent engine (optional Gemini API polish via `GEMINI_API_KEY`).

---

## Quick Start (Local)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Seed official dataset (120 restaurants, 3,000 dishes)
python3 scripts/import_dataset.py --force

# Run server
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000` in your browser, or view interactive OpenAPI docs at `http://localhost:8000/docs`.

---

## Test / Evaluation Token Instructions

### Official Competition Contract: `POST /api/eval/token`

Creates a **fresh isolated user** on every request and returns an exact `{"token": "..."}` payload usable as a `Bearer` token for both `/api/*` and `/mcp`:

```bash
curl -s -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{
    "diet": "veg",
    "allergens": ["peanuts"],
    "city": "Vijayawada",
    "budget": 500
  }'
```

Response:
```json
{
  "token": "<JWT_VALUE>"
}
```

Use the token in `Authorization: Bearer <JWT_VALUE>` for both `/api/*` and `/mcp`.
Backward-compatible auth endpoints (`/api/auth/register`, `/api/auth/login`, `/api/auth/eval-token`, `/api/auth/test-token`) remain active.

---

## Connecting an MCP Client to `/mcp`

### 1. Direct JSON-RPC 2.0 (curl)

```bash
# List all 8 tools
curl -s -X POST https://<YOUR_DEPLOYED_HOST>/mcp \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'

# Call get_menu on R001
curl -s -X POST https://<YOUR_DEPLOYED_HOST>/mcp \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"get_menu","arguments":{"restaurant_id":"R001"}}}'
```

### 2. Claude Desktop / Cursor / MCP Inspector (Streamable HTTP)

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "https://<YOUR_DEPLOYED_HOST>/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_JWT_TOKEN>"
      }
    }
  }
}
```

---

## Running Tests & M6 Intent Evaluation

```bash
# Run integration & security test suite (M1-M5 + eval/token + lifecycle)
python3 tests/test_suite.py

# Run M6 evaluation across all 40 official sample intents
python3 scripts/evaluate_intents.py
```

### Verified Evaluation Summary (`EVALUATION.md` & `evaluation_results.json`)
- **Dataset:** Official `twiggy_genie_v1` (120 restaurants, 3,000 dishes, 40 intents)
- **Total Intents Evaluated:** 40 / 40
- **Task Success Rate:** 40 / 40 (**100.0%**)
- **Constraint Violations:** 0 / 75 checks (75 passed)
- **Average Tool Calls per Intent:** 2.65 (106 total tool calls)
- **Average Latency per Intent:** 19.45 ms
- **Total Execution Time:** 2.391 s
- **Model / API Cost:** ₹0.00 ($0.00 across 0 external API calls; deterministic local engine)
- **Integration & Security Tests:** 9 / 9 passed.

---

## Free Cloud Deployment (Zero Billing Required)

This repository includes `render.yaml`, `Dockerfile`, and `Procfile` for one-click free deployment:

1. **Render (Free Web Service — Recommended)**:
   - Push this folder to a GitHub repository.
   - Open [Render Dashboard](https://dashboard.render.com/) -> **New +** -> **Blueprint** -> select your repo.
   - Render reads `render.yaml` (`plan: free`), installs dependencies, seeds the SQLite database from `data/twiggy_genie_v1/`, and starts `uvicorn app.main:app`.
   - Verify live deployment at `https://<your-service>.onrender.com/health` and `https://<your-service>.onrender.com/mcp`.
2. **Hugging Face Spaces (Docker, Free CPU Basic)**:
   - Create a Docker Space, upload this directory, and set `app_port: 8000` in the Space README frontmatter.
