"""
Saving and reading conversations, messages and tickets.

Users are identified by email. The API passes in only the email from
the verified backend token (auth.get_current_staff_email), never an
email sent by the client. Every read filters by that email, so a user
can only see and continue their own conversations.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from models import (
    Conversation,
    Message,
    SupportCategory,
    SupportTeam,
    Ticket,
    TicketDetails,
    User,
)
from schemas import TriageResult


TITLE_LENGTH = 80

# How many earlier messages are given to the AI as conversation memory
MEMORY_LIMIT = 10


class DatabaseNotReadyError(Exception):
    """The categories or teams have not been seeded (run seed_db.py)."""


def find_user(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email))


def get_or_create_user(db: Session, email: str) -> User:
    """Return the user with this email, creating them if needed."""

    user = find_user(db, email)

    if user is None:
        user = User(email=email)
        db.add(user)
        db.flush()  # gives the new user an id

    return user


def get_user_conversation(db: Session, conversation_id: int,
                          email: str) -> Conversation | None:
    """
    Return the conversation only if it belongs to this email.

    A conversation that does not exist and one that belongs to someone
    else both return None, so the API answers 404 in both cases and does
    not reveal which conversation ids exist.
    """

    return db.scalar(
        select(Conversation)
        .join(Conversation.user)
        .where(Conversation.id == conversation_id, User.email == email)
    )


def get_recent_messages(db: Session, conversation_id: int,
                        limit: int = MEMORY_LIMIT) -> list[dict]:
    """
    The last `limit` messages of ONE conversation, oldest first.

    Only call this after checking that the conversation belongs to the
    user (get_user_conversation). It must be called BEFORE the current
    message is saved, so the current message is never in the history.
    """

    newest_first = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.desc())
        .limit(limit)
    ).all()

    return [
        {"role": message.role, "content": message.content}
        for message in reversed(newest_first)
    ]


def get_original_ticket(db: Session, conversation_id: int) -> Ticket | None:
    """
    The ticket a conversation was opened with (its first ticket), or None.

    Follow-up messages continue this ticket instead of creating a new one.
    Only call this after checking that the conversation belongs to the
    user (get_user_conversation).
    """

    return db.scalar(
        select(Ticket)
        .where(Ticket.conversation_id == conversation_id)
        .order_by(Ticket.id)
        .limit(1)
    )


def format_assistant_message(result: TriageResult, assigned_team: str) -> str:
    """The text saved as the assistant's reply in the conversation."""

    return (
        f"Category: {result.category}\n"
        f"Priority: {result.priority}\n"
        f"Assigned team: {assigned_team}\n"
        f"Summary: {result.summary}\n"
        f"Suggested response: {result.suggested_response}"
    )


def save_triage(db: Session, email: str, conversation_id: int | None,
                message: str, result: TriageResult,
                assigned_team: str,
                existing_ticket: Ticket | None = None,
                contact: str | None = None,
                transaction_id: str | None = None) -> tuple[int, int]:
    """
    Save one triaged support issue in a single transaction:
    the user (if new), the conversation (if new), the user's message,
    the assistant's reply and, for a new support request, a ticket.

    existing_ticket: for a follow-up in a conversation that already has a
    ticket. The two messages are added to the conversation and the
    existing ticket is continued: no new ticket is created and the
    existing ticket is not changed.

    contact, transaction_id: optional details from the customer, saved
    with a NEW ticket only (a follow-up never changes the ticket).

    Returns (ticket_id, conversation_id).
    Raises LookupError if conversation_id is not this user's, or if
    existing_ticket does not belong to that conversation.
    """

    try:
        category = db.scalar(select(SupportCategory).where(
            SupportCategory.name == result.category))
        team = db.scalar(select(SupportTeam).where(
            SupportTeam.name == assigned_team))

        if category is None or team is None:
            raise DatabaseNotReadyError(
                "Support categories and teams are missing. "
                "Run seed_db.py for this database."
            )

        user = get_or_create_user(db, email)

        if conversation_id is None:
            conversation = Conversation(
                user=user, title=message[:TITLE_LENGTH]
            )
            db.add(conversation)
        else:
            conversation = get_user_conversation(db, conversation_id, email)

            if conversation is None:
                raise LookupError("Conversation not found.")

            # Mark the conversation as recently active
            conversation.updated_at = func.now()

        conversation.messages.append(
            Message(role="user", content=message)
        )
        conversation.messages.append(
            Message(role="assistant",
                    content=format_assistant_message(result, assigned_team))
        )

        if existing_ticket is not None:
            # A follow-up continues the conversation's ticket
            if existing_ticket.conversation_id != conversation.id:
                raise LookupError("Ticket not found in this conversation.")
            ticket = existing_ticket
        else:
            ticket = Ticket(
                conversation=conversation,
                category=category,
                team=team,
                priority=result.priority,
                summary=result.summary,
                suggested_response=result.suggested_response,
                original_message=message,
            )
            db.add(ticket)

            if contact or transaction_id:
                ticket.details = TicketDetails(
                    contact=contact, transaction_id=transaction_id
                )

        db.commit()

    except Exception:
        db.rollback()
        raise

    return ticket.id, conversation.id


def list_conversations(db: Session, email: str) -> list[dict]:
    """All conversations of this email, most recently active first."""

    conversations = db.scalars(
        select(Conversation)
        .join(Conversation.user)
        .where(User.email == email)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    )

    return [
        {
            "id": conversation.id,
            "title": conversation.title,
            "created_at": conversation.created_at,
            "updated_at": conversation.updated_at,
        }
        for conversation in conversations
    ]


def conversation_details(conversation: Conversation) -> dict:
    """A conversation with its messages and tickets, oldest first."""

    return {
        "id": conversation.id,
        "title": conversation.title,
        "created_at": conversation.created_at,
        "updated_at": conversation.updated_at,
        "messages": [
            {
                "id": message.id,
                "role": message.role,
                "content": message.content,
                "created_at": message.created_at,
            }
            for message in conversation.messages
        ],
        "tickets": [
            {
                "id": ticket.id,
                "category": ticket.category.name,
                "priority": ticket.priority,
                "assigned_team": ticket.team.name,
                "summary": ticket.summary,
                "suggested_response": ticket.suggested_response,
                "contact": ticket.details.contact if ticket.details else None,
                "transaction_id": (ticket.details.transaction_id
                                   if ticket.details else None),
                "created_at": ticket.created_at,
            }
            for ticket in sorted(conversation.tickets, key=lambda t: t.id)
        ],
    }
