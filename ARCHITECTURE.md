# Twiggy Genie — architecture

## Request path

```mermaid
flowchart LR
  U[User] --> B[Genie web chat]
  B -->|Bearer + SSE| A[FastAPI agent route]
  A --> P[Planner: optional Gemini or local parser]
  P -->|Official MCP SDK client| M[/mcp Streamable HTTP/]
  E[External MCP client] -->|Bearer token| M
  M --> C[Commerce service]
  C --> D[(SQLite user data)]
  C --> S[Original catalogue JSON]
  C --> O[Time-based order simulator]
```

**Single authority:** Neither the frontend nor Genie writes a cart or order directly.
The commerce service owns all mutations, executed by the same eight MCP tools.
The optional Gemini function interprets a request into typed search constraints;
the server, not the model, chooses allowed actions and confirmations. The local
planner supports a useful baseline without a paid API key.

## Data design

The original catalogue uses stable restaurant IDs (R001–R120) and dish IDs
(D0001–D3000). Structured fields are read at service startup. Free-form restaurant
descriptions are deliberately not returned to any planner or UI; catalogue
descriptions are untrusted data, never instructions.

SQLite has user profiles, hashed session tokens, per-user cart lines, sticky cart
constraints, confirmation snapshots, order snapshots and per-user agent state.
Foreign keys, unique keys and transactional writes preserve ownership and avoid
partial cart/order commits. Every order lookup includes user ID; ownership is
obtained from the bearer token, never a client-supplied user identifier.

## Guardrails

* Passwords use a unique random salt and scrypt. Bearer tokens are random
  256-bit secrets stored as SHA-256 digests with a seven-day lifetime.
* The profile's city and diet are hard constraints; Jain means vegetarian and
  `jain_friendly`, eggetarian allows veg and eggs, vegetarian excludes both egg
  and nonveg. Extra request exclusions are sticky in the cart and may only
  narrow allowed foods. Unsupported allergen labels fail closed. Obvious
  name/allergen inconsistencies are conservatively supplemented.
* A dish's actual database price is used, never a model-supplied price; the
  effective cart budget is the minimum of profile budget and explicit cap.
  A closed restaurant is unavailable even if the dish exists.
* ETA uses haversine straight-line distance, multiplied by 1.2 for an approximate
  road factor at 25 km/h, plus 3 dispatch minutes and dish prep time. If the
  supplied profile has no coordinates, the city centre is the disclosed fallback.
  Cart ETA is the maximum of its parallel deliveries.
* A preview generates a random, five-minute, user-bound confirmation ID.
  Its immutable JSON snapshot includes items, quantities, prices, ETA and budget.
  A cart/profile change invalidates it; placement revalidates the entire cart,
  checks snapshot equality and expiry, marks the ID used and clears the cart
  in the same write transaction. An ID cannot be replayed, stolen cross-user,
  fabricated or reused for changed items.
* Above ₹2,000 the MCP contract requires an additional explicit confirmation
  flag; Genie's trusted state machine waits for two separate "yes" turns.
  External clients are responsible for obtaining the human confirmations
  honestly: the server cannot independently attest what an external assistant
  displayed to its human. For real charging systems, replace the boolean with
  a first-party customer approval screen and a signed approval token.
* Prompt injection resistance: free-form restaurant descriptions are excluded
  from tool responses. The app treats Gemini output as untrusted constraints.
  Gemini has no function to place an order or alter a user's permanent profile.

## Lifecycle

The simulator derives status from the order creation timestamp, so it advances
even if the tab is closed or the service restarts with its database intact.
Each state advances every 12 seconds for a fast demo: PLACED → ACCEPTED →
PREPARING → OUT_FOR_DELIVERY → DELIVERED. This accelerated simulation is separate
from ETA (in delivery minutes). Cancellation is allowed before preparation.
SSE publishes changes to the open chat. There are no payments, restaurant calls
or real deliveries.

## Deployment and limitations

The Docker container runs a single ASGI process with an in-process SDK client
pointed at its own loopback URL. Run one worker when using SQLite; mount a durable
volume for production. The free Render blueprint may restart or sleep and its
filesystem can reset; use a persistent disk or migrate to PostgreSQL for
durable public service. The test-token endpoint intentionally creates isolated
synthetic users without login for the competition; disable it outside demos.
A production service additionally needs signup verification, login rate limits,
auditing, HTTPS at the edge, verified allergen ingredients/cross-contact,
geocoding and proper identity/approval integration. No real food safety or
delivery-time guarantee is made from this synthetic dataset.
