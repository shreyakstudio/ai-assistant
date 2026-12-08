
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import auth
from auth import get_current_staff_email
from database import get_db
from services import conversation_service, rag_service
from services.ai_service import get_response, get_triage_result


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Refuse to start if BACKEND_JWT_SECRET or STAFF_EMAILS are missing
    # or invalid. The error names the setting, never its value.
    auth.load_auth_settings()
    yield


app = FastAPI(title="Intelligent Support Triage Agent", lifespan=lifespan)

# No CORS middleware: browsers never call this API directly. The Next.js
# server calls it, with a short-lived signed token for the signed-in
# staff member (see auth.py).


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

        return value


class TriageRequest(ChatRequest):
    """
    A triage request. The user is identified ONLY by the verified token
    (get_current_staff_email), never by an email in the request.
    """

    conversation_id: int | None = Field(default=None, gt=0)


DATABASE_ERROR = HTTPException(
    status_code=503,
    detail="The database is unavailable. Please try again later."
)

CONVERSATION_NOT_FOUND = HTTPException(
    status_code=404,
    detail="Conversation not found."
)


@app.get("/")
def home():
    return {"message": "AI Assistant is running!"}


@app.post("/chat")
def chat(request: ChatRequest,
         email: str = Depends(get_current_staff_email)):
    try:
        response = get_response(request.message)
        return {"response": response}

    except RuntimeError:
        raise HTTPException(
            status_code=502,
            detail="Unable to get a response from the AI service."
        )


@app.post("/triage")
def triage(request: TriageRequest,
           email: str = Depends(get_current_staff_email),
           db: Session = Depends(get_db)):

    # Conversation memory: a new conversation starts with no history.
    history = []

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

        result_dict = result.model_dump()
        result_dict["assigned_team"] = assigned_team
        result_dict["routing_method"] = routing_method
        result_dict["tools_used"] = tools_used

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
        )

    except LookupError:
        raise CONVERSATION_NOT_FOUND

    except conversation_service.DatabaseNotReadyError:
        raise HTTPException(
            status_code=503,
            detail="The database has not been set up. Run seed_db.py."
        )

    except SQLAlchemyError:
        raise DATABASE_ERROR

    result_dict["ticket_id"] = ticket_id
    result_dict["conversation_id"] = conversation_id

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
