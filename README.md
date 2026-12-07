# Intelligent Support Triage Agent

An internship project (West Coast Technologies LLP) that reads a customer
support message and uses AI plus Python rules to decide:

- **category**: what kind of problem it is
- **priority**: how urgent it is
- **assigned team**: who should handle it
- **summary**: a short description of the problem
- **suggested response**: a safe reply the support agent can send

It also includes a general AI chat interface (Month 1).

---

## Technology stack

| Part     | Technology |
|----------|------------|
| Frontend | Next.js, React, TypeScript, Tailwind CSS, react-markdown |
| Backend  | Python, FastAPI, Pydantic, Uvicorn |
| AI       | Groq API via the Groq Python SDK, model `openai/gpt-oss-20b` |
| Tests    | Python `unittest` + `unittest.mock` (built in, no extra install) |
| Tools    | Git, GitHub, Python virtual environment |

---

## Project structure

```
ai-assistant/
├── main.py                  # FastAPI app and API endpoints
├── schemas.py               # Pydantic models (TriageResult, RoutingDecision)
├── services/
│   └── ai_service.py        # Groq calls, agent loop, validation rules
├── tools/
│   └── support_tools.py     # Python tools the AI can call
├── tests/
│   ├── test_triage.py       # Automated tests (AI is mocked)
│   └── live_scenarios.py    # Manual check against the real Groq API
├── requirements.txt
└── frontend/                # Next.js chat interface
    └── app/page.tsx
```

---

## Architecture

```
 Browser (Next.js, localhost:3000)
        │  POST /chat  { "message": "..." }
        ▼
 FastAPI backend (main.py, localhost:8000)
        │
        ├── /chat   ──► get_response()      ──► Groq (plain chat)
        │
        └── /triage ──► get_triage_result()
                          │
                          ├─ Step 1: Groq classification (JSON) ──► Pydantic validation
                          ├─ Step 2: AI agent tool-calling loop  ──► Python tools
                          ├─ Step 3: Python priority rules
                          └─ Step 4: Suggested-response safety check
```

### Frontend ↔ backend communication

The chat page (`frontend/app/page.tsx`) sends a `fetch` POST request with JSON
`{ "message": "..." }` to `http://127.0.0.1:8000/chat`. It shows a
"Thinking..." state while waiting, renders the AI answer as Markdown, and shows
an error message if the request fails. CORS in `main.py` allows
`http://localhost:3000`.

The frontend currently uses `/chat` only. The `/triage` endpoint is used through
the API (for example from `/docs`, `curl` or the tests).

---

## Support categories, priorities and teams

| Category               | Team              |
|------------------------|-------------------|
| Payment Issues         | Payments Support  |
| Account & Login Issues | Account Support   |
| Technical Issues       | Technical Support |
| Refund & Cancellation  | Refunds Support   |

Priority levels:

- **High**: significant financial impact, account lockout, complete outage,
  or urgent business disruption
- **Medium**: a specific feature is not working but the rest is usable
- **Low**: general questions or non-urgent requests

Classification rule: duplicate or incorrect charges are **Payment Issues**,
even if the customer asks for a refund.

---

## AI classification flow (`get_triage_result`)

**Step 1: Classification.** Groq receives a system prompt with the category,
priority and response guidelines and must return JSON
(`response_format={"type": "json_object"}`, `temperature=0`). The JSON is
validated by the Pydantic model `TriageResult`. An unknown category, unknown
priority, missing field or invalid JSON fails, and the API returns HTTP 502.

**Step 2: AI agent with tool calling.** See below.

**Step 3: Python priority rules (final say).** `validate_priority()` overrides
the AI for clear cases:

| Category               | Message contains                                   | Priority |
|------------------------|----------------------------------------------------|----------|
| Account & Login Issues | the whole word "locked" or "lockout"               | High     |
| Payment Issues         | "charged twice", "duplicate charge", "wrong amount charged", ... | High |
| Technical Issues       | "outage", "app is down", "nothing works", ...      | High     |
| Refund & Cancellation  | "cancel my subscription", "unsubscribe", ...       | Low      |

If no rule matches, the AI's priority is kept.

**Step 4: Suggested-response validation.** `contains_unsupported_claim()` uses
regular expressions to detect replies that:

- promise refunds or timelines ("5-7 business days")
- claim an action was taken ("has been escalated")
- invent email addresses or phone numbers
- tell the customer to contact a team

If such a claim is found, the reply is replaced with a safe, category-specific
message from `get_safe_response()`.

---

## Tool-calling flow (`run_routing_agent`)

After classification, the AI acts as a small **routing agent**:

1. Groq receives the classified ticket and the two tool definitions
   (`tool_choice="auto"`, so the AI decides which tools to call).
2. If the AI requests tools, Python **validates each request** in `run_tool()`:
   - the tool name must be in `AVAILABLE_TOOLS`
   - the arguments must be valid JSON
   - the category must be valid and must match the classified category
3. The real Python function runs, and its result (or an error message) is
   **sent back to the AI** as a `tool` message.
4. The loop repeats until the AI gives a final JSON answer
   `{"assigned_team": "...", "priority": "..."}`.
5. The final answer is validated (`parse_routing_decision()`):
   - it must be valid JSON matching the `RoutingDecision` schema
   - `get_support_team` must actually have been called
   - the team must equal the Python mapping

Safety limits:

- at most `MAX_AGENT_STEPS = 4` AI calls in the loop
- at most `MAX_TOOL_CALLS = 6` tool calls in total
- several tool calls in one AI reply are supported

**Fallback:** if the agent fails for any reason (Groq error, invalid JSON, wrong
team, too many steps), the backend calls `get_support_team()` directly and keeps
the classification priority. The response then shows
`"routing_method": "python_fallback"`, so failures are visible rather than
hidden.

### Python support tools (`tools/support_tools.py`)

| Tool | Input | Output |
|------|-------|--------|
| `get_support_team(category)` | a category | team name, or `"Unassigned"` |
| `get_priority_guidance(category)` | a category | `{"High": ..., "Medium": ..., "Low": ...}` rules for that category, or `{}` |

Both tools are deterministic: the same input always gives the same output.

---

## API endpoints

| Method | Path      | Body                  | Description |
|--------|-----------|-----------------------|-------------|
| GET    | `/`       | none                  | Health check |
| POST   | `/chat`   | `{"message": "..."}`  | General AI chat. Returns `{"response": "..."}` |
| POST   | `/triage` | `{"message": "..."}`  | Support triage (see example below) |

Example `/triage` response:

```json
{
  "category": "Payment Issues",
  "priority": "High",
  "summary": "Customer was charged twice for one order.",
  "suggested_response": "I'm sorry to hear about the payment issue. ...",
  "assigned_team": "Payments Support",
  "routing_method": "ai_agent",
  "tools_used": ["get_support_team", "get_priority_guidance"]
}
```

Errors:

- **422**: empty, whitespace-only, missing or non-text `message`.
  The AI is not called.
- **502**: the AI service failed or returned an invalid classification.

Interactive API docs are available at `http://127.0.0.1:8000/docs` while the
backend is running.

---

## Running the project locally

### 1. Backend

```bash
cd ai-assistant
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

Create a file named `.env` in the project root (it is ignored by Git):

```
GROQ_API_KEY=your-groq-api-key-here
```

Start the server:

```bash
uvicorn main:app --reload
```

The backend runs at `http://127.0.0.1:8000`.

### 2. Frontend (in a second terminal)

```bash
cd ai-assistant/frontend
npm install
npm run dev
```

Open `http://localhost:3000`.

### 3. Try the triage endpoint

```bash
curl -X POST http://127.0.0.1:8000/triage \
  -H "Content-Type: application/json" \
  -d '{"message": "I was charged twice for my order."}'
```

---

## Environment variables

| Name           | Required | Description |
|----------------|----------|-------------|
| `GROQ_API_KEY` | Yes      | Groq API key, read from `.env` by `python-dotenv` |

The backend will not start without it. Never commit `.env`.

---

## Testing

### Automated tests (no API key or internet needed)

```bash
source venv/bin/activate
python -m unittest discover tests -v
```

`tests/test_triage.py` replaces the Groq client with a mock, so the AI's
answers are fixed and no real API calls are made. It covers:

- the Python tools and tool-request validation (unknown tool, bad JSON,
  invalid or mismatched category, a tool crashing)
- the priority rules and the suggested-response validator
- 10 scenarios through the `/triage` API:
  1. duplicate payment
  2. account locked
  3. a specific feature failing
  4. complete outage
  5. subscription cancellation
  6. delayed refund (with an unsafe promise that gets replaced)
  7. general account question
  8. ambiguous complaint
  9. empty or invalid requests
  10. AI failures: service down, invalid JSON, unknown category, unknown tool,
      wrong team, endless tool calls, agent API error
- the Month 1 `/` and `/chat` endpoints

Because the AI is mocked, these tests check **our code's logic** (validation,
tool execution, the loop, fallbacks, priority rules), not how well the real
model classifies.

### Live scenario check (real Groq API)

```bash
python tests/live_scenarios.py
```

This sends 8 realistic messages to the real AI and prints the category,
priority, team, routing method, summary and suggested response for each. It
uses your API key and needs internet access. Review the output manually.

### Frontend checks

```bash
cd frontend
npm run build
npm run lint
```

---

## Roadmap

- **Month 1 (done):** FastAPI backend, AI integration, Next.js chat UI,
  Markdown rendering, loading and error handling, Git/GitHub.
- **Month 2 (this work):** categories, priorities, Python tools, structured
  classification, AI tool calling with a bounded agent loop, output validation,
  tests and documentation.
- **Month 3 (planned):** PostgreSQL storage of tickets.
- **Later:** memory, RAG, deployment, authentication.

## Known limitations

- Priority rules and the response validator use keyword and regex matching.
  They can miss unusual wording, and the validator is deliberately strict
  (it may replace some acceptable replies with the safe fallback).
- Classification quality depends on the AI model. The automated tests mock
  the AI, so real-model accuracy must be checked with `tests/live_scenarios.py`.
- The frontend does not yet have a triage view; `/triage` is used via the API.
- No database: results are not stored (planned for Month 3).
