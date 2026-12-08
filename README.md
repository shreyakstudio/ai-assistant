# Intelligent Support Triage Agent

An internship project (West Coast Technologies LLP) that reads a customer
support message and uses AI, Python rules, a PostgreSQL database and
retrieval-augmented generation (RAG) to decide:

- **category**: what kind of problem it is
- **priority**: how urgent it is
- **assigned team**: who should handle it
- **summary**: a short description of the problem
- **suggested response**: a safe reply the support agent can send

Each triaged issue is saved as a ticket inside a conversation. Follow-up
messages use the earlier conversation as memory, and answers about policies
are grounded in sample policy documents.

> **Important limitations of this prototype**
>
> - **The policy documents are fictional.** The four documents in
>   `knowledge_base/` are fictional sample policies written only to
>   demonstrate RAG. They are not policies of West Coast Technologies LLP
>   or of any real company.
> - **Email is identification only, not authentication.** A user is
>   identified by the email they type. There is no password or login, so
>   anyone who enters the same email can see that email's conversations.
>   This is not secure multi-user access.
> - **No real actions are performed.** The system never processes payments,
>   refunds, cancellations or account changes, and its replies must not
>   claim that it did.

---

## Technology stack

| Part       | Technology |
|------------|------------|
| Frontend   | Next.js 16, React 19, TypeScript, Tailwind CSS, react-markdown |
| Backend    | Python 3.13, FastAPI, Pydantic, Uvicorn |
| Database   | PostgreSQL 17 with the pgvector extension, SQLAlchemy 2, Psycopg 3 |
| AI         | Groq API via the Groq Python SDK, model `openai/gpt-oss-20b` |
| Embeddings | FastEmbed with `BAAI/bge-small-en-v1.5` (384 dimensions), runs locally on the CPU |
| Tests      | Python `unittest` + `unittest.mock` (built in) |

Groq is the only external service. Embeddings are generated locally and are
free; no paid embedding or vector-database service is used.

---

## Project structure

```
ai-assistant/
├── main.py                      # FastAPI app and API endpoints
├── schemas.py                   # Pydantic models (TriageResult, RoutingDecision)
├── database.py                  # SQLAlchemy engine, sessions, get_db()
├── models.py                    # Database tables (8 tables)
├── init_db.py                   # Create the tables (--target dev|test)
├── seed_db.py                   # Add categories and teams (--target dev|test)
├── ingest_documents.py          # Embed and store the policies (--target dev|test)
├── knowledge_base/              # FICTIONAL sample policy documents (Markdown)
├── services/
│   ├── ai_service.py            # Groq calls, agent loop, validation rules
│   ├── conversation_service.py  # Users, conversations, messages, tickets, memory
│   ├── embedding_service.py     # FastEmbed model (local embeddings)
│   └── rag_service.py           # Chunking, ingestion and retrieval
├── tools/
│   └── support_tools.py         # Python tools + category→team mapping
├── tests/                       # Automated tests (AI is mocked)
├── requirements.txt
├── .env.example                 # Variable names only, no secrets
└── frontend/                    # Next.js app (frontend/app/page.tsx)
```

---

## Architecture

```
 Browser (Next.js, localhost:3000)
   │  POST /triage { message, user_email, conversation_id? }
   │  GET  /conversations?user_email=...
   ▼
 FastAPI backend (main.py, localhost:8000)
   │
   ├─ 1. Ownership check: conversation must belong to user_email (else 404)
   ├─ 2. Memory: last 10 messages of THIS conversation    ──► PostgreSQL
   ├─ 3. RAG: embed message (FastEmbed) and find the closest
   │         policy chunks with pgvector                   ──► PostgreSQL
   ├─ 4. Triage (services/ai_service.py)
   │       a. Groq classification (JSON) with history + policy context
   │       b. AI agent tool-calling loop ──► Python tools
   │       c. Python priority rules
   │       d. Suggested-response safety check (incl. timeline grounding)
   └─ 5. Save user, conversation, both messages and ticket ──► PostgreSQL
```

### Frontend ↔ backend communication

The page (`frontend/app/page.tsx`) is a client component that calls the API
with `fetch` and JSON:

- `POST /triage` with the message, the user's email and, when continuing,
  the active `conversation_id`
- `GET /conversations` and `GET /conversations/{id}` for the history panel

CORS in `main.py` allows `http://localhost:3000`. The `/chat` endpoint from
Month 1 still exists but is not used by the current page.

### Frontend features

- **Email field**: required to analyse an issue; the page explains that it
  is identification only, not authentication.
- **Conversation history**: "Show my conversations" lists the email's
  conversations; selecting one shows its messages and tickets, and the next
  message continues it (memory).
- **New Conversation**: clears the active conversation, so the next message
  starts with no memory.
- **Policy sources**: shows the document titles that were retrieved for the
  answer, each marked "Fictional sample policy", or a note when no policy
  matched or the lookup was unavailable.
- The Month 2 result display (category, priority, team, summary, suggested
  response, routing method, tools used) is unchanged.

---

## Database

### Tables and relationships

```
users 1─N conversations 1─N messages
                │
                1─N tickets N─1 support_categories
                         N─1 support_teams
documents 1─N document_chunks (embedding vector(384))
```

- A **ticket** belongs to a conversation; its user is the conversation's user.
- **messages** have the role `user` or `assistant`.
- **document_chunks** store a piece of a policy document and its embedding.

### PostgreSQL and pgvector setup (macOS, Homebrew)

```bash
brew install postgresql@17 pgvector
brew services start postgresql@17
createdb support_triage
createdb support_triage_test
```

`init_db.py` enables the `vector` extension in each database.

### Initialise, seed and load documents

Run these for the test database first, then for the development database:

```bash
python init_db.py --target test         # create tables (never drops anything)
python seed_db.py --target test         # add categories and teams
python ingest_documents.py --target test

python init_db.py --target dev
python seed_db.py --target dev
python ingest_documents.py --target dev
```

All three scripts are safe to run again. `--target test` refuses to run unless
`TEST_DATABASE_URL` is set, differs from `DATABASE_URL` and names a database
ending in `_test`. Passwords are never printed.

---

## Support categories, priorities and teams

| Category               | Team              |
|------------------------|-------------------|
| Payment Issues         | Payments Support  |
| Account & Login Issues | Account Support   |
| Technical Issues       | Technical Support |
| Refund & Cancellation  | Refunds Support   |

`TEAM_MAPPING` in `tools/support_tools.py` is the single source of truth;
`seed_db.py` copies it into the database.

Priority levels:

- **High**: significant financial impact, account lockout, complete outage,
  or urgent business disruption
- **Medium**: a specific feature is not working but the rest is usable
- **Low**: general questions or non-urgent requests

---

## AI classification flow (`get_triage_result`)

**Step 1: Classification.** Groq receives:

1. a system prompt with the category, priority and response rules, the
   memory instructions and the **policy context** (see RAG below);
2. the **conversation history** as real `user` / `assistant` messages;
3. the customer's current message.

It must return JSON (`response_format={"type": "json_object"}`,
`temperature=0`), validated by the Pydantic model `TriageResult`. Invalid
output returns HTTP 502.

**Step 2: AI agent with tool calling.** See below.

**Step 3: Python priority rules (final say).** `validate_priority()`
overrides the AI for clear cases:

| Category               | Message contains                                   | Priority |
|------------------------|----------------------------------------------------|----------|
| Account & Login Issues | the whole word "locked" or "lockout"               | High     |
| Payment Issues         | "charged twice", "duplicate charge", ...           | High     |
| Technical Issues       | "outage", "app is down", "nothing works", ...      | High     |
| Refund & Cancellation  | "cancel my subscription", "unsubscribe", ...       | Low      |

**Step 4: Suggested-response validation.** `contains_unsupported_claim()`
detects replies that promise refunds, claim an action was taken ("has been
processed", "we have approved"), invent contact details, or tell the
customer to contact a team. It also checks **timelines** (see below). If any
check fails, the reply is replaced by a safe, category-specific message from
`get_safe_response()`.

---

## Tool-calling flow (`run_routing_agent`)

1. Groq receives the classified ticket and two tool definitions
   (`tool_choice="auto"`).
2. Each tool request is validated in `run_tool()` (known tool name, valid
   JSON, valid category that matches the classification).
3. The real Python function runs and its result is sent back to the AI as a
   `tool` message.
4. The loop repeats until the AI returns `{"assigned_team", "priority"}`,
   which is checked against the Python mapping.

Limits: at most 4 AI calls and 6 tool calls. If the agent fails, the backend
calls `get_support_team()` directly (`"routing_method": "python_fallback"`).

| Tool | Output |
|------|--------|
| `get_support_team(category)` | team name, or `"Unassigned"` |
| `get_priority_guidance(category)` | High / Medium / Low rules for the category |

---

## Conversation memory

- When `conversation_id` is sent, the backend first checks that the
  conversation belongs to `user_email`.
- It then loads the **last 10 messages of that conversation only**
  (`get_recent_messages`), newest 10 first and then put back in time order.
- These are passed to Groq as `user` and `assistant` messages before the
  current message, so follow-ups such as "Has it been sent yet?" are
  understood.
- The history is loaded **before** the current message is saved, so the
  current message is never duplicated.
- A new conversation (no `conversation_id`) starts with no history. Messages
  from other conversations or other users are never included.

---

## RAG (retrieval-augmented generation)

### Sample policy documents (fictional)

`knowledge_base/` contains four Markdown documents, each starting with a
"FICTIONAL SAMPLE POLICY" banner:

| File | Title | Examples of content |
|------|-------|---------------------|
| `payment_policy.md` | Payment Policy | duplicate charges, bank holds (3–5 business days), failed payment retry (24 hours) |
| `refund_policy.md` | Refund Policy | 30-day eligibility, review in 2 business days, approved refunds in 5–7 business days, cancellation |
| `login_troubleshooting_guide.md` | Login Troubleshooting Guide | reset link valid 60 minutes, lockout after 5 attempts for 30 minutes, 2FA |
| `account_policy.md` | Account Policy | email change (24-hour link), inactive accounts, 30-day deletion grace period |

### Ingestion (`python ingest_documents.py --target dev|test`)

1. **Chunking**: each document is split at its `## ` sections. Sections
   shorter than 200 characters are merged with the next one; sections longer
   than 1,200 characters are split at paragraph breaks. Every chunk starts
   with `"<document title> - <section>"` so it makes sense on its own. The
   fictional banner is not used as policy content.
2. **Embedding**: each chunk is turned into a list of 384 numbers with
   FastEmbed (`BAAI/bge-small-en-v1.5`) on the local CPU. Texts with similar
   meaning get similar numbers.
3. **Storage**: the document (title, filename) goes into `documents` and each
   chunk with its embedding into `document_chunks`.

Running it again is safe: unchanged documents are skipped, a changed document
has only its own chunks replaced, and other documents are never touched. The
first run downloads the model (about 65 MB) into `.fastembed_cache/`.

### Retrieval

1. The customer's message is embedded (`query_embed`, which adds the search
   instruction BGE models expect).
2. pgvector finds the **top 3** chunks by **cosine distance**
   (`embedding <=> query`), closest first.
3. Chunks with a distance above **0.33** are ignored. This threshold was
   measured on the sample documents: related questions had a best match of
   0.10–0.30, unrelated ones (bugs, outages, small talk) 0.38 or more.
4. `sources` lists each retrieved document once, with the label
   "Fictional sample policy".

`policy_status` in the response is `found`, `no_relevant_policy` or
`unavailable` (embedding model or database could not be used). When nothing
is retrieved, the AI is told that no policy information is available and
must not state policy rules or timelines.

### Context injection and grounding rules

The retrieved chunks are placed in the system prompt under
"POLICY CONTEXT (FICTIONAL SAMPLE POLICIES ...)", with these rules:

- use the policy context as the only source of policy facts;
- if it does not answer the question, say that the available policy
  information does not specify it;
- only mention a timeline that appears exactly in the policy context;
- policies describe rules; never say a refund, cancellation, payment or
  account change has been completed or approved.

### Timeline safety

The code checks this independently of the AI. Any time period in the
suggested response ("5–7 business days", "5 to 7 business days",
"24 hours", "30 days", ...) must appear **exactly** in the chunks retrieved
for that request. Otherwise the safe fallback response is used. For example,
with the Refund Policy retrieved:

| Reply mentions | Result |
|----------------|--------|
| "within 5-7 business days" | allowed (in the Refund Policy) |
| "within 5 business days" | rejected (only part of "5–7") |
| "within 3-5 business days" | rejected (that is in the Payment Policy, which was not retrieved) |
| any timeline when no policy was retrieved | rejected |

---

## API endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET  | `/` | Health check |
| POST | `/chat` | General AI chat (Month 1, unchanged) |
| POST | `/triage` | Triage, memory, RAG and saving (see below) |
| GET  | `/conversations?user_email=...` | That email's conversations, most recent first |
| GET  | `/conversations/{id}?user_email=...` | Messages and tickets of one conversation (404 if not that email's) |

`POST /triage` body:

```json
{ "message": "When will my approved refund arrive?",
  "user_email": "alice@example.com",
  "conversation_id": 12 }
```

`user_email` is optional in the API: without it nothing is saved and
`ticket_id` / `conversation_id` are `null`. `conversation_id` requires
`user_email`. The frontend always sends an email.

Example response:

```json
{
  "category": "Refund & Cancellation",
  "priority": "Medium",
  "summary": "Customer asks when an approved refund will arrive.",
  "suggested_response": "...",
  "assigned_team": "Refunds Support",
  "routing_method": "ai_agent",
  "tools_used": ["get_support_team", "get_priority_guidance"],
  "sources": [
    { "title": "Refund Policy", "filename": "refund_policy.md",
      "label": "Fictional sample policy" }
  ],
  "policy_status": "found",
  "ticket_id": 7,
  "conversation_id": 12
}
```

Errors: **422** invalid input (empty message, invalid email, `conversation_id`
without email); **404** conversation not found or not that email's; **502**
the AI service failed (nothing is saved); **503** the database is unavailable
or not seeded.

Interactive API docs: `http://127.0.0.1:8000/docs`.

---

## Running the project locally

### 1. Backend

```bash
cd ai-assistant
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env              # then fill in your own values
```

Set up the databases as described in [Database](#database), then:

```bash
uvicorn main:app --reload
```

### 2. Frontend (second terminal)

```bash
cd ai-assistant/frontend
npm install
npm run dev
```

Open `http://localhost:3000`, enter an email and describe an issue.

---

## Environment variables

| Name | Required | Description |
|------|----------|-------------|
| `GROQ_API_KEY` | Yes | Groq API key |
| `DATABASE_URL` | Yes | Development database, e.g. `postgresql+psycopg://localhost/support_triage` |
| `TEST_DATABASE_URL` | For database tests | Test database; its name must end in `_test` |
| `BACKEND_JWT_SECRET` | For authentication (Month 4) | Verifies the 60-second tokens from the Next.js server; at least 32 bytes; must differ from the frontend's `AUTH_SECRET` |
| `STAFF_EMAILS` | For authentication (Month 4) | Comma-separated list of approved staff emails |

Values live in `.env`, which is ignored by Git. Never commit it.

> **Month 4 status:** `auth.py` contains the token check
> (`get_current_staff_email`), but it is **not attached to any endpoint
> yet**. Until it is, the email limitation described at the top of this
> file still applies.

---

## Testing

```bash
source venv/bin/activate
python -m unittest discover tests -v
```

- The Groq API is **always mocked**; no API key or AI calls are needed.
- Database tests use **only** `TEST_DATABASE_URL`. Each test runs in a
  transaction that is rolled back, so nothing is saved, and a check fails
  the run if the development database was ever connected to.
- Database tests are skipped when `TEST_DATABASE_URL` is not set.
  `DATABASE_URL` must still be set (normally from `.env`) because
  `database.py` reads it on import; the tests never connect to it.
- `tests/test_rag.py` has real-model retrieval tests that run once
  `python ingest_documents.py --target test` has been run.

| File | Covers |
|------|--------|
| `test_triage.py` | Month 2: tools, tool loop, priority rules, validator, 10 scenarios |
| `test_init_db.py`, `test_seed_db.py` | Database setup and seeding |
| `test_conversations.py` | Users, conversations, messages, tickets, ownership, 503 handling |
| `test_memory.py` | History sent to the AI, roles, order, 10-message limit, isolation |
| `test_rag.py` | Sample documents, chunking, ingestion, duplicates, retrieval, threshold, real model |
| `test_grounding.py` | Policy context in the prompt, timeline grounding, completed-action claims, API sources |

Other checks:

```bash
python tests/live_scenarios.py      # real Groq calls (uses your API key)
cd frontend && npm run build && npm run lint
```

---

## Roadmap

- **Month 1 (done):** FastAPI backend, AI integration, Next.js UI.
- **Month 2 (done):** categories, priorities, Python tools, structured
  classification, AI tool calling, output validation, tests.
- **Month 3 (done):** PostgreSQL persistence, conversation memory, RAG with
  fictional sample policies, grounded timelines, frontend history and sources.
- **Later (not implemented):** real authentication, deployment.

## Known limitations

- Email identification is not authentication (see the top of this file).
- The policies are fictional samples; answers based on them are not real
  company policy.
- Priority rules and the response validator use keyword and regex matching.
  They can miss unusual wording, and the validator is deliberately strict:
  it can replace acceptable replies with the safe fallback (for example a
  reply that quotes "has been approved").
- Timelines written in words ("a week") are not detected by the timeline
  check.
- The relevance threshold (0.33) was tuned on four short documents; more or
  different documents may need a new value.
- Memory uses the last 10 messages only; older context is not used.
- The AI is mocked in automated tests; real classification quality must be
  checked with `tests/live_scenarios.py` or the app.
- Database tables are created with `create_all()` (no migrations); changing a
  table later requires recreating it.
