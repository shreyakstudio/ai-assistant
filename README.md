# Intelligent Support Triage Agent

An internship project (West Coast Technologies LLP) that reads a customer
support message and uses AI, Python rules, a PostgreSQL database and
retrieval-augmented generation (RAG) to decide:

- **category**: what kind of problem it is
- **priority**: how urgent it is
- **assigned team**: who should handle it
- **summary**: a short description of the problem
- **suggested response**: a safe reply the support agent can send

Each new support request is saved as a ticket inside a new conversation.
Follow-up messages continue that conversation and its ticket: they are
answered with the earlier conversation as memory and saved as new messages,
while the ticket keeps its ID, category, priority and assigned team. Answers
about policies are grounded in sample policy documents.

> **Important limitations of this prototype**
>
> - **The policy documents are fictional.** The four documents in
>   `knowledge_base/` are fictional sample policies written only to
>   demonstrate RAG. They are not policies of West Coast Technologies LLP
>   or of any real company.
> - **Staff-only access.** Staff sign in with Google; only verified Google
>   accounts on the `STAFF_EMAILS` allowlist can use the app or the API.
>   Each staff member sees only their own conversations. This is a
>   prototype: there are no roles, no audit log and no production
>   deployment yet (see [Authentication](#authentication)).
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
├── auth.py                      # Backend token check (get_current_staff_email)
├── email_utils.py               # Email normalization shared by the backend
├── request_control.py           # Per-user rate limits and safe retries (in memory)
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
└── frontend/                    # Next.js app
    ├── auth.ts                  # Auth.js: Google sign-in, STAFF_EMAILS rule
    ├── proxy.ts                 # Redirects signed-out visitors to sign-in
    ├── instrumentation.ts       # Checks the server settings at startup
    ├── next.config.ts           # Security headers
    ├── app/page.tsx             # Server page: session + allowlist check
    ├── app/triage-app.tsx       # The triage UI (client component)
    ├── app/api/auth/            # Auth.js sign-in/out routes
    ├── app/api/backend/         # Server routes that forward to FastAPI
    ├── lib/backend.ts           # Session check, token, forwarding
    ├── lib/backend-token.ts     # Signs the 60-second backend token
    ├── lib/staff.ts             # Allowlist and email rules
    ├── lib/config.ts            # Startup settings check
    ├── tests/                   # Frontend unit tests (npm test)
    └── .env.example             # Frontend variable names, no secrets
```

---

## Architecture

```
 Browser
   │  Google sign-in (Auth.js); encrypted HttpOnly session cookie
   │  POST /api/backend/triage { message, conversation_id? }
   │  GET  /api/backend/conversations[/{id}]
   ▼
 Next.js server (localhost:3000)
   │  checks the session and STAFF_EMAILS, signs a 60-second token
   │  Authorization: Bearer <token>   (sub = staff email)
   ▼
 FastAPI backend (main.py, localhost:8000)
   │
   ├─ 0. Verify the token and STAFF_EMAILS (else 401 / 403)
   ├─ 1. Ownership check: conversation must belong to that email (else 404)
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

The browser never calls FastAPI directly. The page
(`frontend/app/triage-app.tsx`, rendered by the server page
`frontend/app/page.tsx`) calls this app's own server routes, which forward
the request to FastAPI as the signed-in staff member:

| Browser calls | Forwarded to FastAPI |
|---------------|----------------------|
| `POST /api/backend/triage` `{ message, conversation_id? }` | `POST /triage` |
| `GET /api/backend/conversations` | `GET /conversations` |
| `GET /api/backend/conversations/{id}` | `GET /conversations/{id}` |

The FastAPI address (`BACKEND_URL`) and `BACKEND_JWT_SECRET` are server-side
settings only; they are never sent to the browser. CORS has been removed
from `main.py` because the browser no longer calls FastAPI. The `/chat`
endpoint from Month 1 still exists (now protected) but is not used by the
page and has no forwarding route.

### Frontend features

- **Sign-in**: signed-out visitors are sent to the Google sign-in page. The
  page shows "Signed in as …" and a Sign out button. If the session expires
  or the account is removed from `STAFF_EMAILS`, the page says so and keeps
  the typed message.
- **Conversation history**: lists the signed-in staff member's own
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
                         1─0..1 ticket_details
documents 1─N document_chunks (embedding vector(384))
```

- A **ticket** belongs to a conversation; its user is the conversation's user.
- **messages** have the role `user` or `assistant`.
- **ticket_details** (optional, one row per ticket): the contact and the
  transaction or order ID a customer gave with a new complaint. Shown to
  staff only and never sent to the AI service. After updating, run
  `python init_db.py --target test` and `--target dev` once: it only adds
  this missing table and leaves existing tables and data unchanged.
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
  conversation belongs to the signed-in staff member (the email in the
  verified token).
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
| GET  | `/` | Liveness check (public) |
| GET  | `/health/ready` | Readiness check (public): 200 `{"status": "ready"}` when the database answers, else 503 |
| POST | `/chat` | General AI chat (Month 1) — **development only** (`APP_ENV=development`), **token required** |
| POST | `/triage` | Triage, memory, RAG and saving (see below) — **token required** |
| GET  | `/conversations` | The signed-in staff member's conversations, most recent first — **token required** |
| GET  | `/conversations/{id}` | Messages and tickets of one conversation (404 if not theirs) — **token required** |

Every endpoint except `/` and `/health/ready` needs
`Authorization: Bearer <token>` (see
[Authentication](#authentication)). The user is taken **only** from the
verified token; the API has no `user_email` field or query parameter.

`POST /triage` body:

```json
{ "message": "When will my approved refund arrive?",
  "conversation_id": 12,
  "request_id": "3f1c2a9e-5b7d-4c1e-9a0b-2d4e6f8a1b3c" }
```

- `message`: 1–4000 characters (after trimming).
- `conversation_id` (optional): continue one of your conversations. A
  follow-up does not create a ticket: it is saved as new messages in the
  conversation and the response returns the conversation's original ticket
  (same `ticket_id`, category, priority and assigned team) with
  `"ticket_status": "continued"`. Without it, a new conversation and ticket
  are created (`"ticket_status": "created"`).
- `contact` (optional, up to 200 characters) and `transaction_id`
  (optional, up to 100 characters): single-line details from the customer
  complaint form, saved with a **new** ticket for staff (ignored for a
  follow-up). They are never sent to the AI service.
- `request_id` (optional UUID): the page creates one per message and sends
  it again when the same message is retried. A retry of a request that
  already finished returns the **same** result instead of creating a second
  ticket; a retry while it is still running gets 409.

Unknown fields are rejected with 422, including the old `user_email` field,
so an outdated client fails clearly instead of being trusted.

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
  "conversation_id": 12,
  "ticket_status": "created"
}
```

Errors: **401** missing, invalid or expired token; **403** the token's email
is not in `STAFF_EMAILS`; **422** invalid input (empty or too long message,
unknown field such as `user_email`, `conversation_id` not a positive
number, `request_id` not a UUID or reused for another message); **404**
conversation not found or not the signed-in user's; **409** the same
request is still being processed; **429** too many requests (see
`Retry-After`); **502** the AI service failed; **503** the database is
unavailable or not set up; **504** the AI service took too long. Nothing is
saved on 502 or 504, so the message can simply be sent again. Error
messages are generic: setup details are only written to the server log.

Interactive API docs (`/docs`, `/redoc`, `/openapi.json`) are served only
when `APP_ENV=development`: `http://127.0.0.1:8000/docs`.

### Reliability and abuse protection

- **Groq time limits** (`services/ai_service.py`): each request may take at
  most 15 seconds and is retried at most once (network error, timeout, rate
  limit or server error). A whole triage has a 40-second budget; if the
  routing agent runs out of time, the Python team mapping is used; if the
  classification cannot finish, the API answers 504. The Next.js server
  waits 60 seconds, longer than this budget.
- **Rate limits** (`request_control.py`): 10 triage requests and 10 chat
  requests per staff member per minute (429 with `Retry-After`).
- **No duplicate tickets on retry**: see `request_id` above.
- Rate-limit counts and saved results are kept **in memory** in the
  backend process. This suits one backend instance (a single free-tier
  server). They reset when the server restarts, and several instances
  would each keep their own.
- **Logs** never contain customer messages, AI output, tokens or secrets:
  errors are logged by type (and HTTP status) only.
- **Security headers** (`frontend/next.config.ts`): Content Security
  Policy, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy`, `Permissions-Policy` and HSTS on every page and route.
- **Startup checks**: the backend refuses to start without valid auth
  settings; the frontend (`frontend/instrumentation.ts`) exits at startup
  if a required setting is missing or invalid, naming the setting but never
  its value. The embedding model is loaded once at startup in the
  background and kept in memory; after a failed load it is not retried for
  60 seconds.

---

## Authentication

### How it works

1. **Sign-in (Auth.js / next-auth v5, `frontend/auth.ts`).** Staff sign in
   with Google. The `signIn` callback accepts only Google accounts whose
   email Google has verified (`email_verified`) and that are listed in
   `STAFF_EMAILS`. The email comes from Google's signed profile, never from
   the browser. Others see "Access denied".
2. **Session.** Auth.js keeps the session in an encrypted, HttpOnly cookie
   (`AUTH_SECRET`), valid for at most 8 hours. There is no session table.
3. **Page protection.** `frontend/proxy.ts` (Next.js 16's name for
   middleware) redirects signed-out visitors to the sign-in page. The page
   itself checks the session and `STAFF_EMAILS` again on the server.
4. **Server routes (`frontend/app/api/backend/…`, `frontend/lib/backend.ts`).**
   Every request checks the session (else 401) and `STAFF_EMAILS` (else
   403), then signs a new HS256 token with `BACKEND_JWT_SECRET`:
   `sub` = staff email, `iss` = `support-triage-web`,
   `aud` = `support-triage-api`, `iat`, `exp` = `iat` + 60 seconds (and a
   random `jti`). POST requests from another website are refused (Origin
   check). Tokens and secrets are never logged.
5. **FastAPI (`auth.py`).** `get_current_staff_email` is attached to
   `/chat`, `/triage`, `/conversations` and `/conversations/{id}`. It
   verifies the signature, algorithm, issuer, audience and expiry (10
   seconds of clock skew), requires all claims, and checks `STAFF_EMAILS`
   again. Missing, invalid or expired token → 401; email not approved → 403.
   The backend refuses to start if `BACKEND_JWT_SECRET` or `STAFF_EMAILS`
   is missing or invalid.
6. **Ownership.** All conversation queries filter by the email from the
   token, so a staff member can never read or continue another staff
   member's conversation (404).

`STAFF_EMAILS` is checked on every request, so removing an email takes
effect immediately (restart both servers after editing the env files).
`AUTH_SECRET` and `BACKEND_JWT_SECRET` must be **different** values.

### Google OAuth setup (local development)

1. In the [Google Cloud Console](https://console.cloud.google.com/), create
   a project (or pick one) and configure the **OAuth consent screen**
   (External, Testing mode is fine; add the staff accounts as test users).
2. Create **Credentials → OAuth client ID → Web application**.
3. Authorized JavaScript origin: `http://localhost:3000`. Authorized
   redirect URI: `http://localhost:3000/api/auth/callback/google`.
4. Put the client ID and secret in `frontend/.env.local` as
   `AUTH_GOOGLE_ID` and `AUTH_GOOGLE_SECRET`. Never commit them.
5. Generate the two secrets (run twice, use different values):

   ```bash
   openssl rand -base64 32
   ```

   One is `AUTH_SECRET` (frontend only). The other is `BACKEND_JWT_SECRET`,
   set to the **same** value in `frontend/.env.local` and the backend `.env`.
6. Set the same `STAFF_EMAILS` list in both files.

Open the app at `http://localhost:3000` (the host registered with Google).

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

Before the first run, copy `frontend/.env.example` to `frontend/.env.local`
and fill it in (see [Google OAuth setup](#google-oauth-setup-local-development)).

Open `http://localhost:3000`, sign in with an approved Google account and
describe an issue.

---

## Environment variables

| Name | Required | Description |
|------|----------|-------------|
| `GROQ_API_KEY` | Yes | Groq API key |
| `DATABASE_URL` | Yes | Development database, e.g. `postgresql+psycopg://localhost/support_triage` |
| `TEST_DATABASE_URL` | For database tests | Test database; its name must end in `_test` |
| `BACKEND_JWT_SECRET` | Yes | Verifies the 60-second tokens from the Next.js server; at least 32 bytes; must differ from the frontend's `AUTH_SECRET` |
| `STAFF_EMAILS` | Yes | Comma-separated list of approved staff emails |
| `APP_ENV` | No | `development` turns on the API docs and `/chat`. Anything else (or unset) means production: both are off |
| `EMBEDDING_CACHE_DIR` | No | Where the embedding model is stored; default `.fastembed_cache`. Point it to a persistent disk on a host so the model is not downloaded after every restart |

Values live in `.env`, which is ignored by Git. Never commit it.

Frontend (`frontend/.env.local`, server-side only — none of these has a
`NEXT_PUBLIC_` prefix, so none reaches the browser):

| Name | Required | Description |
|------|----------|-------------|
| `AUTH_SECRET` | Yes | Encrypts the Auth.js session cookie |
| `AUTH_GOOGLE_ID` | Yes | Google OAuth client ID |
| `AUTH_GOOGLE_SECRET` | Yes | Google OAuth client secret |
| `STAFF_EMAILS` | Yes | Same list as the backend |
| `BACKEND_JWT_SECRET` | Yes | Same value as the backend |
| `BACKEND_URL` | No | FastAPI address; default `http://127.0.0.1:8000` |
| `AUTH_URL` / `AUTH_TRUST_HOST` | Deployment only | See the Auth.js deployment docs |

---

## Testing

```bash
source venv/bin/activate
python -m unittest discover tests -v
```

- The Groq API is **always mocked**; no API key or AI calls are needed.
- Authentication tests use a **dummy secret and allowlist** set inside the
  tests; your `.env` values are never used for them.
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
| `test_conversations.py` | Users, conversations, messages, tickets, ownership, 503 handling; follow-ups keep the original ticket, new requests create one |
| `test_memory.py` | History sent to the AI, roles, order, 10-message limit, isolation |
| `test_rag.py` | Sample documents, chunking, ingestion, duplicates, retrieval, threshold, real model |
| `test_grounding.py` | Policy context in the prompt, timeline grounding, completed-action claims, API sources |
| `test_auth.py` | Token verification (claims, algorithm, expiry, skew, secrets), settings validation, 401/403 |
| `test_triage.py` (`ProtectedEndpointTests`) | Every endpoint requires a token; unapproved email → 403; identity only from the token |
| `test_conversations.py` | Also: no cross-user access to history, detail or continuing a conversation; a retried request saves one ticket |
| `test_reliability.py` | Groq timeouts, retry limit and time budget (504), safe retries (`request_id`), rate limits, message length, docs and `/chat` off in production, logs without customer text, readiness, embedding model loading |

Frontend tests (no network, dummy secrets):

```bash
cd frontend && npm test
```

They cover the startup settings check (`lib/config.ts`), the security
headers (`next.config.ts`), the sign-in allowlist rule (verified Google email on
`STAFF_EMAILS` only) and the backend token (claims, 60-second expiry,
secret checks). One test also verifies a frontend-made token with the real
`auth.py` when the backend `venv` exists.

Other checks:

```bash
python tests/live_scenarios.py      # real Groq calls (uses your API key)
cd frontend && npm test && npm run build && npm run lint
```

---

## Roadmap

- **Month 1 (done):** FastAPI backend, AI integration, Next.js UI.
- **Month 2 (done):** categories, priorities, Python tools, structured
  classification, AI tool calling, output validation, tests.
- **Month 3 (done):** PostgreSQL persistence, conversation memory, RAG with
  fictional sample policies, grounded timelines, frontend history and sources.
- **Month 4 (in progress):** Google sign-in for approved staff (Auth.js),
  short-lived signed tokens between Next.js and FastAPI, protected
  endpoints.
- **Later (not implemented):** deployment, roles, audit logging.

## Known limitations

- Rate limits and retry protection are kept in memory in one backend
  process: they reset on restart and are not shared between several
  instances (see [Reliability and abuse protection](#reliability-and-abuse-protection)).
- The Content Security Policy allows inline scripts (`'unsafe-inline'`),
  which Next.js needs without a per-request nonce.

- Access is all-or-nothing: every approved staff member has the same
  permissions (no roles), and each sees only their own conversations.
- Signing out ends the session in this browser; an already-issued backend
  token stays valid for at most 60 seconds.
- Real Google sign-in needs your own OAuth client and cannot be covered by
  the automated tests; the allowlist rule and the token handling are.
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
