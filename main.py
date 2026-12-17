
import logging
import os
import threading
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import auth
from auth import get_current_staff_email
from database import get_db
from request_control import IdempotencyStore, RateLimiter, request_fingerprint
from services import conversation_service, embedding_service, rag_service
from services.ai_service import (
    AITimeoutError,
    get_response,
    get_safe_response,
    get_triage_result,
)

logger = logging.getLogger(__name__)


def is_development() -> bool:
    """
    APP_ENV=development turns on the developer-only features (the API
    docs and /chat). Anything else, including no value, is treated as
    production, so a forgotten setting fails safe.
    """

    return os.getenv("APP_ENV", "").strip().lower() == "development"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Refuse to start if BACKEND_JWT_SECRET or STAFF_EMAILS are missing
    # or invalid. The error names the setting, never its value.
    auth.load_auth_settings()

    # Application logs go to stderr with a timestamp (no-op if the
    # server already configured logging). They never contain customer
    # messages, tokens or secrets.
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    # Load the embedding model in the background, so the first request
    # does not wait for it and it is not loaded again later
    threading.Thread(target=embedding_service.warm_up,
                     name="embedding-warm-up", daemon=True).start()
    yield


# The interactive docs and the OpenAPI schema describe the whole API, so
# they are only served in development
_DEV = is_development()

app = FastAPI(
    title="Intelligent Support Triage Agent",
    lifespan=lifespan,
    docs_url="/docs" if _DEV else None,
    redoc_url="/redoc" if _DEV else None,
    openapi_url="/openapi.json" if _DEV else None,
)

# No CORS middleware: browsers never call this API directly. The Next.js
# server calls it, with a short-lived signed token for the signed-in
# staff member (see auth.py).


# Longest customer message accepted (characters, after trimming)
MAX_MESSAGE_CHARS = 4000

# Longest optional complaint details accepted (characters, after trimming)
MAX_DETAIL_CHARS = {"contact": 200, "transaction_id": 100}


class ChatRequest(BaseModel):
    # Unknown fields (for example an old "user_email") are rejected
    model_config = ConfigDict(extra="forbid")

    message: str

    @field_validator("message")
    @classmethod
    def validate_message(cls, value):
        value = value.strip()

        if not value:
            raise ValueError("Message cannot be empty.")

        if len(value) > MAX_MESSAGE_CHARS:
            raise ValueError(
                f"Message is too long (at most {MAX_MESSAGE_CHARS} characters)."
            )

        return value


class TriageRequest(ChatRequest):
    """
    A triage request. The user is identified ONLY by the verified token
    (get_current_staff_email), never by an email in the request.
    """

    conversation_id: int | None = Field(default=None, gt=0)

    # Chosen by the browser for each new message and sent again when the
    # same message is retried, so a retry never creates a second ticket
    request_id: UUID | None = None

    # Optional details from the customer complaint form, saved with a NEW
    # ticket for staff (ignored for a follow-up). Never sent to the AI.
    contact: str | None = None
    transaction_id: str | None = None

    @field_validator("contact", "transaction_id")
    @classmethod
    def validate_detail(cls, value, info):
        if value is None:
            return None

        value = value.strip()

        if not value:
            return None

        limit = MAX_DETAIL_CHARS[info.field_name]

        if len(value) > limit:
            raise ValueError(f"Too long (at most {limit} characters).")

        if any(not character.isprintable() for character in value):
            raise ValueError("Must be a single line of text.")

        return value


DATABASE_ERROR = HTTPException(
    status_code=503,
    detail="The database is unavailable. Please try again later."
)

CONVERSATION_NOT_FOUND = HTTPException(
    status_code=404,
    detail="Conversation not found."
)

SERVICE_UNAVAILABLE = HTTPException(
    status_code=503,
    detail="The support service is temporarily unavailable. "
           "Please try again later."
)

# ---------------------------------------------------------------
# Per-user limits (one backend process; see request_control.py)
# ---------------------------------------------------------------

TRIAGE_RATE_LIMIT = RateLimiter(limit=10, window_seconds=60)
CHAT_RATE_LIMIT = RateLimiter(limit=10, window_seconds=60)
TRIAGE_RESULTS = IdempotencyStore(ttl_seconds=600, max_entries=1000)


def reset_request_controls():
    """Forget all counts and saved results (used by the tests)."""

    TRIAGE_RATE_LIMIT.reset()
    CHAT_RATE_LIMIT.reset()
    TRIAGE_RESULTS.reset()


def enforce_rate_limit(limiter: RateLimiter, email: str):
    retry_after = limiter.check(email)

    if retry_after is not None:
        logger.warning("Rate limit reached for a staff member.")
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please wait a moment and try again.",
            headers={"Retry-After": str(retry_after)},
        )


def triage_user(email: str = Depends(get_current_staff_email)) -> str:
    """The signed-in staff member, within their triage rate limit."""

    enforce_rate_limit(TRIAGE_RATE_LIMIT, email)
    return email


def chat_enabled():
    """/chat is a development-only tool: the page does not use it."""

    if not is_development():
        raise HTTPException(status_code=404, detail="Not Found")


def chat_user(email: str = Depends(get_current_staff_email)) -> str:
    enforce_rate_limit(CHAT_RATE_LIMIT, email)
    return email


AI_TIMEOUT = HTTPException(
    status_code=504,
    detail="The AI service took too long to respond. Please try again."
)


@app.get("/")
def home():
    return {"message": "AI Assistant is running!"}


@app.get("/health/ready")
def readiness(db: Session = Depends(get_db)):
    """
    Public readiness check for the hosting platform: is the database
    reachable? Gives no details about the failure.
    """

    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as error:
        logger.error("Readiness check failed: %s", type(error).__name__)
        return JSONResponse(status_code=503, content={"status": "not ready"})

    return {"status": "ready"}


@app.post("/chat", dependencies=[Depends(chat_enabled)])
def chat(request: ChatRequest,
         email: str = Depends(chat_user)):
    try:
        response = get_response(request.message)
        return {"response": response}

    except AITimeoutError:
        raise AI_TIMEOUT

    except RuntimeError:
        raise HTTPException(
            status_code=502,
            detail="Unable to get a response from the AI service."
        )


@app.post("/triage")
def triage(request: TriageRequest,
           email: str = Depends(triage_user),
           db: Session = Depends(get_db)):

    if request.request_id is None:
        return run_triage(request, email, db)

    # A retry of a request that already finished returns the same result,
    # so no second ticket is created. The key includes the email, so one
    # user can never receive another user's result.
    key = (email, str(request.request_id))
    fingerprint = request_fingerprint(request.message,
                                      request.conversation_id)
    state, saved_result = TRIAGE_RESULTS.begin(key, fingerprint)

    if state == TRIAGE_RESULTS.DONE:
        return saved_result

    if state == TRIAGE_RESULTS.IN_PROGRESS:
        raise HTTPException(
            status_code=409,
            detail="This message is still being processed. "
                   "Please wait a moment and try again."
        )

    if state == TRIAGE_RESULTS.MISMATCH:
        raise HTTPException(
            status_code=422,
            detail="This request_id was already used for a different message."
        )

    try:
        result = run_triage(request, email, db)
    except BaseException:
        # Nothing was saved: the same request may be tried again
        TRIAGE_RESULTS.abandon(key)
        raise

    TRIAGE_RESULTS.complete(key, result)
    return result


def run_triage(request: TriageRequest, email: str, db: Session) -> dict:

    # Conversation memory: a new conversation starts with no history.
    history = []

    # A follow-up in a conversation that already has a ticket continues
    # that ticket; only a new support request creates a ticket.
    original_ticket = None
    ticket_values = None  # (category, priority, team) of that ticket

    # Check ownership BEFORE calling the AI, so a request for someone
    # else's conversation is rejected without using the AI service.
    if request.conversation_id is not None:
        try:
            conversation = conversation_service.get_user_conversation(
                db, request.conversation_id, email
            )

            if conversation is None:
                raise CONVERSATION_NOT_FOUND

            # Load the last messages BEFORE saving the current one,
            # so the current message is never duplicated in the history.
            history = conversation_service.get_recent_messages(
                db, conversation.id
            )

            original_ticket = conversation_service.get_original_ticket(
                db, conversation.id
            )

            if original_ticket is not None:
                ticket_values = (original_ticket.category.name,
                                 original_ticket.priority,
                                 original_ticket.team.name)

        except SQLAlchemyError:
            raise DATABASE_ERROR

    # RAG: find the fictional sample policy text related to the message.
    # If retrieval is unavailable, the AI is told it has no policy text.
    policy_chunks, policy_status = rag_service.find_policy_context(
        db, request.message
    )

    try:
        result, assigned_team, routing_method, tools_used = (
            get_triage_result(
                request.message,
                history=history,
                policy_chunks=policy_chunks,
            )
        )

        if ticket_values is not None:
            # Follow-up: the ticket keeps its category, priority and team.
            # The new message is answered (with the conversation as
            # memory), but it does not re-route or re-prioritise the
            # ticket. A safe fallback reply is matched to the ticket.
            safe_fallback = (result.suggested_response
                             == get_safe_response(result.category))
            result.category, result.priority, assigned_team = ticket_values
            if safe_fallback:
                result.suggested_response = get_safe_response(result.category)

        result_dict = result.model_dump()
        result_dict["assigned_team"] = assigned_team
        result_dict["routing_method"] = routing_method
        result_dict["tools_used"] = tools_used

    # Nothing has been saved yet, so the user can simply try again
    except AITimeoutError:
        raise AI_TIMEOUT

    except RuntimeError:
        raise HTTPException(
            status_code=502,
            detail="Unable to process the support issue."
        )

    # Only documents that were actually retrieved are listed
    result_dict["sources"] = rag_service.sources_from_chunks(policy_chunks)
    result_dict["policy_status"] = policy_status

    try:
        ticket_id, conversation_id = conversation_service.save_triage(
            db,
            email=email,
            conversation_id=request.conversation_id,
            message=request.message,
            result=result,
            assigned_team=assigned_team,
            existing_ticket=original_ticket,
            contact=request.contact,
            transaction_id=request.transaction_id,
        )

    except LookupError:
        raise CONVERSATION_NOT_FOUND

    except conversation_service.DatabaseNotReadyError:
        # The fix is for the operator, not the user
        logger.error("Support categories or teams are missing: "
                     "run seed_db.py for this database.")
        raise SERVICE_UNAVAILABLE

    except SQLAlchemyError as error:
        logger.error("Saving the triage failed: %s", type(error).__name__)
        raise DATABASE_ERROR

    result_dict["ticket_id"] = ticket_id
    result_dict["conversation_id"] = conversation_id
    # "created" for a new support request, "continued" for a follow-up
    result_dict["ticket_status"] = (
        "continued" if original_ticket is not None else "created"
    )

    return result_dict


@app.get("/conversations")
def get_conversations(email: str = Depends(get_current_staff_email),
                      db: Session = Depends(get_db)):
    try:
        return conversation_service.list_conversations(db, email)
    except SQLAlchemyError:
        raise DATABASE_ERROR


@app.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int,
                     email: str = Depends(get_current_staff_email),
                     db: Session = Depends(get_db)):
    try:
        conversation = conversation_service.get_user_conversation(
            db, conversation_id, email
        )

        if conversation is None:
            raise CONVERSATION_NOT_FOUND

        return conversation_service.conversation_details(conversation)

    except SQLAlchemyError:
        raise DATABASE_ERROR
