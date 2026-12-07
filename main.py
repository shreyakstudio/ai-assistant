
import re

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database import get_db
from services import conversation_service, rag_service
from services.ai_service import get_response, get_triage_result


app = FastAPI(title="Intelligent Support Triage Agent")


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str

    @field_validator("message")
    @classmethod
    def validate_message(cls, value):
        value = value.strip()

        if not value:
            raise ValueError("Message cannot be empty.")

        return value


# Email is only used to identify a user in this local prototype.
# It is NOT authentication and NOT secure multi-user access.
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(value: str) -> str:
    """Trim and lowercase an email, and check its basic format."""

    value = value.strip().lower()

    if len(value) > 320 or not EMAIL_PATTERN.match(value):
        raise ValueError("Please provide a valid email address.")

    return value


class TriageRequest(ChatRequest):
    """
    A triage request. If user_email is given, the result is saved.
    Without it, triage works as before and nothing is saved.
    """

    user_email: str | None = None
    conversation_id: int | None = Field(default=None, gt=0)

    @field_validator("user_email")
    @classmethod
    def validate_user_email(cls, value):
        if value is None:
            return None

        return normalize_email(value)

    @model_validator(mode="after")
    def conversation_needs_email(self):
        if self.conversation_id is not None and self.user_email is None:
            raise ValueError(
                "user_email is required to continue a conversation."
            )

        return self


def email_from_query(user_email: str) -> str:
    """Validate the user_email query parameter."""

    try:
        return normalize_email(user_email)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))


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
def chat(request: ChatRequest):
    try:
        response = get_response(request.message)
        return {"response": response}

    except RuntimeError:
        raise HTTPException(
            status_code=502,
            detail="Unable to get a response from the AI service."
        )


@app.post("/triage")
def triage(request: TriageRequest, db: Session = Depends(get_db)):

    # Conversation memory: a new conversation starts with no history.
    history = []

    # Check ownership BEFORE calling the AI, so a request for someone
    # else's conversation is rejected without using the AI service.
    if request.conversation_id is not None:
        try:
            conversation = conversation_service.get_user_conversation(
                db, request.conversation_id, request.user_email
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
    result_dict["ticket_id"] = None
    result_dict["conversation_id"] = None

    if request.user_email is None:
        return result_dict

    try:
        ticket_id, conversation_id = conversation_service.save_triage(
            db,
            email=request.user_email,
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
def get_conversations(user_email: str, db: Session = Depends(get_db)):
    email = email_from_query(user_email)

    try:
        return conversation_service.list_conversations(db, email)
    except SQLAlchemyError:
        raise DATABASE_ERROR


@app.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, user_email: str,
                     db: Session = Depends(get_db)):
    email = email_from_query(user_email)

    try:
        conversation = conversation_service.get_user_conversation(
            db, conversation_id, email
        )

        if conversation is None:
            raise CONVERSATION_NOT_FOUND

        return conversation_service.conversation_details(conversation)

    except SQLAlchemyError:
        raise DATABASE_ERROR
