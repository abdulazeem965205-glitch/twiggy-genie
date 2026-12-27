# AI Usage Log — Twiggy Genie (India AI Open Round 2)

## Summary
- **Assistant Used:** Gemini (autonomous senior engineering agent)
- **Runtime LLM Dependency:** None required. The core Genie intent engine (`app/genie_agent.py`) is 100% deterministic Python so the submission runs with zero paid API credits. Optional Gemini API reply polishing is supported if `GEMINI_API_KEY` is provided in `.env`.

## Development Breakdown
1. **Dataset Inspection**: Parsed official `twiggy_genie_v1.zip` (120 restaurants, 3,000 dishes, 40 intents); identified 8 restaurants with embedded prompt-injection strings and verified city/cuisine/price distributions.
2. **Backend & MCP Implementation**: Generated `app/database.py`, `app/auth.py`, `app/guardrails.py`, `app/commerce.py`, `app/mcp_server.py`, `app/genie_agent.py`, and `app/main.py` using FastAPI + SQLite with stdlib PBKDF2-SHA256 and HS256 JWT.
3. **Frontend UI**: Built responsive zero-build vanilla HTML/CSS/JS frontend (`app/static/`) with SSE chat streaming, visible MCP tool traces, restaurant/menu explorer, live cart, confirmation modal, order tracker, and profile preferences.
4. **Testing & Evaluation**: Built and executed `tests/test_suite.py` (7/7 passing) and `scripts/evaluate_intents.py` across all 40 official intents. Initial run achieved 37/40 (92.5%) due to Pune/Delhi lacking exact "biryani" dish names; added safe ingredient-keyword fallback without relaxing guardrails, achieving **40/40 (100.0%)** intents and **75/75 (100.0%)** constraint checks.
5. **Deployment & Docs**: Prepared `Dockerfile`, `render.yaml`, `Procfile`, `.env.example`, `README.md`, and `ARCHITECTURE.md`.
