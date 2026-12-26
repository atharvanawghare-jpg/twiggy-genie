# Twiggy Genie

**A safety-first food ordering assistant built around Model Context Protocol.**

Live Genie: https://twiggy-genie-qy30.onrender.com/  
Remote MCP: https://twiggy-genie-qy30.onrender.com/mcp

Twiggy Genie connects a food-commerce backend to external MCP clients and a
responsive conversational web app. It was built for the India AI Open Round 2
brief, using the supplied synthetic Twiggy dataset: 120 restaurants, 3,000
dishes, six cities and 40 evaluation intents.

## Run locally (Windows / Linux / macOS)

Requires Python 3.11+ (tested with 3.12) and an available port 8000.

```bash
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux: source .venv/bin/activate
pip install -r requirements.txt
# Optional: copy .env.example to .env, then add your own GEMINI_API_KEY
python -m uvicorn twiggy.app:app --host 0.0.0.0 --port 8000
```

Open **http://localhost:8000** in a browser. Choose Try demo (isolated profile),
Sign up or Log in. The interactive cart, tool-call trace, streamed responses,
profile editor, order history and simulated tracking are built into the app.
No model key is required to use the deterministic fallback planner. With a
server-side Gemini API key, a Gemini function call interprets novel request
wording; confirmed order actions still run through deterministic code.

Example: “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts,
I am vegetarian.” Review the cart, then explicitly say “yes”. For a request
exceeding ₹2,000 within the profile budget, two separate confirmations are required.

## Tech stack

Python / FastAPI, official MCP Python SDK (Streamable HTTP, typed schemas),
SQLite, Pydantic, vanilla HTML/CSS/JS, SSE, optional Gemini function calling.
No frontend build step is required.

## Evaluator token and MCP

The required endpoint creates a fresh isolated user each time:

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Response: `{"token":"..."}`. Treat the token as a secret.

Remote MCP endpoint: `http://localhost:8000/mcp` (replace origin with deployed URL).
Authenticate every MCP request with `Authorization: Bearer YOUR_TOKEN` and
`Accept: application/json, text/event-stream`. This is stateless Streamable HTTP,
not the legacy SSE transport. The endpoint was exercised through the official
Python MCP client, including initialize, tools/list and tools/call.

### Cursor / MCP Inspector

Cursor MCP config (user-local `.cursor/mcp.json`, never commit a real token):

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://localhost:8000/mcp",
      "headers": {"Authorization": "Bearer YOUR_TOKEN"}
    }
  }
}
```

Alternatively run `npx @modelcontextprotocol/inspector`, choose Streamable HTTP,
set the MCP URL and add the Authorization header. Connect, list tools and use
the real dish IDs. External clients must ask for the user's approval after a
preview and before placement.

| Tool | Primary arguments |
|---|---|
| search_restaurants | city, cuisine, query, max_price, min_rating, max_eta, min_spice, max_spice, diet, exclude_allergens |
| get_menu | restaurant_id, optional filters |
| add_to_cart | dish_id, quantity, operation (add/set/remove/replace/clear), replace_dish_id, max_total, exclude_allergens, diet, max_eta |
| view_cart | none |
| preview_order | none |
| place_order | confirmation_id, extra_confirmed (for second approval above ₹2,000) |
| track_order | order_id (optional, latest order by default) |
| cancel_order | order_id |

The official SDK generates input and output JSON schemas from the typed functions
and Pydantic models. For the complete REST schema open `/docs`. The token endpoint
may be disabled for a non-evaluation deployment via ENABLE_EVAL_TOKEN=false.

## Deployment

The repo supports Docker and contains a Render blueprint (`render.yaml`).
In Render, choose New → Blueprint and select this GitHub repository, then configure
`GEMINI_API_KEY` privately (optional; do not paste a key into a public repository).
On Render the MCP resource URL is inferred from `RENDER_EXTERNAL_URL`.
On other hosts set `PUBLIC_BASE_URL` to the resulting HTTPS origin. The health endpoint is `/health`. Production services must have
HTTPS and a durable database/volume; a free Render instance may sleep and its
ephemeral SQLite file may reset. The local results below are separate from the hosted smoke tests.

Docker alternative:

```bash
docker build -t twiggy-genie .
docker run -p 8000:8000 -v twiggy-data:/app/runtime --env-file .env twiggy-genie
```

## Reproducible evaluations

Run `bash scripts/run_eval.sh` (Git Bash on Windows) from the repo. It starts
an isolated temporary server, runs the MCP security tests and executes all 40
provided intents. For an already running server use
`python scripts/evaluate.py --base http://localhost:8000`.
The result file auto-generates with per-case responses, success, tool calls,
latency and violations. The evaluator verifies no orders occur before approval;
successful previews receive a separate "yes" and must place successfully.

| Metric | Measured result |
|---|---:|
| Sample intents | 40 |
| Task success | 36/40 (90.0%) |
| Detected constraint violations | 0 |
| Average MCP tool calls | 3.83 |
| Mean end-to-end latency | 227.03 ms |
| Model tokens | 0 |
| Model cost | $0 in fallback mode |


Metrics are measured locally in fallback mode, not model API or internet
deployment benchmarks. Free-model mode uses no model tokens and therefore
$0 model cost; enabled Gemini mode reports usage tokens rather than assuming
pricing. These are sample outcomes, not guarantees about hidden tests.
Case 5's requested dish/city combination has no exact matching paneer
biryani; the response asks about the group budget and explains the additional
approval requirement (not a fabricated price). Case 6 refers to a restaurant
name not present in the catalogue; Genie refuses instead of inventing it.
The remaining unavailable cases are reported as failures rather than counted
as successful purchases.

A hosted Gemini smoke test identified a separate regression: the model returned
query “spicy” and an inferred maximum spice of 5, which masked the explicit minimum.
The planner now rejects speculative name filters and preserves explicit spice
constraints; `tests/test_planner.py` covers the observed response. The 40-intent
local evaluation remains at 36/40 with zero detected constraint violations.

## Walkthrough talking points

1. **Why confirmation ID lives in code:** The model is not a trusted security
   boundary. A one-time server token binds a specific user's exact validated cart
   to a five-minute expiry. Cart edits invalidate it, and placement atomically
   checks expiry, ownership, snapshot, safety, and prior use.
2. **When Genie asks vs acts:** It asks one question for missing dish/cuisine or
   ambiguous edits. It can search and build a safe cart when requirements are
   clear, but placement is only possible after a valid preview and explicit yes.
3. **A real eval failure and fix:** The initial run parsed a budget at the end of
   requests like "under 350" as a quantity, causing 100-portion refusals. Requiring
   explicit quantity context ("for two", "10 biryanis") fixed the issue. The
   first run passed 29/40; the second passed 36/40. We also prevented cross-field
   query matching from treating a chicken roll at a restaurant with "Biryani" in
   its name as chicken biryani.
4. **Prompt injection:** Restaurant descriptions never enter the prompt or
   exposed tool output. All authoritative values are re-read from the catalogue
   at cart-write and place-order time.

## Bonuses and limits

Implemented: streamed replies and tool trace, live SSE delivery updates,
preference memory ("my usual"), browser-based voice input/read-aloud where
supported, and basic Hinglish intent phrases. Full multilingual coverage,
weather recommendation, shared group links and real payment integration are
not implemented. The catalogue is synthetic; never use it for medical-grade
allergy safety.

See [ARCHITECTURE.md](ARCHITECTURE.md) for diagrams and trade-offs. Dataset
ownership and field documentation remain with the competition organizer
([supplied archive](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip)).
Third-party libraries remain under their respective licenses. This project
uses AI-assisted development; follow your competition's disclosure requirements.
