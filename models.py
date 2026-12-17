"""
Database models (tables) for the Intelligent Support Triage Agent.

Each class below is one PostgreSQL table. This file only describes
the tables; it does not create them.

Note: users are identified by email only. This is a local prototype
and is NOT authentication or secure multi-user access.
"""

from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


# Number of values produced by the embedding model (BAAI/bge-small-en-v1.5)
EMBEDDING_DIMENSIONS = 384


def created_at_column():
    """A timezone-aware timestamp set by PostgreSQL when a row is inserted."""
    return mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    created_at: Mapped[datetime] = created_at_column()

    # One user has many conversations
    conversations: Mapped[list["Conversation"]] = relationship(
        back_populates="user"
    )


class SupportCategory(Base):
    __tablename__ = "support_categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)

    # One category is used by many tickets
    tickets: Mapped[list["Ticket"]] = relationship(back_populates="category")


class SupportTeam(Base):
    __tablename__ = "support_teams"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)

    # One team is assigned many tickets
    tickets: Mapped[list["Ticket"]] = relationship(back_populates="team")


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )
    title: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="conversations")

    # Messages are part of the conversation: deleting the conversation
    # deletes its messages. They are always loaded in time order.
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.id"
    )

    tickets: Mapped[list["Ticket"]] = relationship(
        back_populates="conversation"
    )


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint(
            "role IN ('user', 'assistant')",
            name="ck_messages_role"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = created_at_column()

    conversation: Mapped["Conversation"] = relationship(
        back_populates="messages"
    )


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (
        CheckConstraint(
            "priority IN ('Low', 'Medium', 'High')",
            name="ck_tickets_priority"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id"), nullable=False, index=True
    )
    category_id: Mapped[int] = mapped_column(
        ForeignKey("support_categories.id"), nullable=False
    )
    team_id: Mapped[int] = mapped_column(
        ForeignKey("support_teams.id"), nullable=False
    )
    priority: Mapped[str] = mapped_column(String(10), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_response: Mapped[str] = mapped_column(Text, nullable=False)
    original_message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = created_at_column()

    conversation: Mapped["Conversation"] = relationship(
        back_populates="tickets"
    )
    category: Mapped["SupportCategory"] = relationship(
        back_populates="tickets"
    )
    team: Mapped["SupportTeam"] = relationship(back_populates="tickets")

    # Optional contact and transaction details given with the complaint
    details: Mapped["TicketDetails | None"] = relationship(
        back_populates="ticket", uselist=False
    )


class TicketDetails(Base):
    """
    Optional details a customer gives with a new complaint: how to
    contact them and a transaction or order ID. Kept in their own table
    (one row per ticket, only when something was given), so existing
    tickets and tables are unchanged. Never sent to the AI service.
    """

    __tablename__ = "ticket_details"

    ticket_id: Mapped[int] = mapped_column(
        ForeignKey("tickets.id"), primary_key=True
    )
    contact: Mapped[str | None] = mapped_column(String(200))
    transaction_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = created_at_column()

    ticket: Mapped["Ticket"] = relationship(back_populates="details")


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    filename: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False
    )
    created_at: Mapped[datetime] = created_at_column()

    # Chunks are part of the document: deleting the document
    # deletes its chunks.
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="DocumentChunk.id"
    )


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(
        Vector(EMBEDDING_DIMENSIONS), nullable=False
    )
    created_at: Mapped[datetime] = created_at_column()

    document: Mapped["Document"] = relationship(back_populates="chunks")
