"""The tables, as SQLAlchemy models.

A change here needs a new migration in `migrations/versions/`; a test
(`alembic check`) fails when the two disagree.
"""

from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# A vector column has a fixed size, and it must match the embedding model's output.
EMBEDDING_DIMENSIONS = 768
# Which word endings and filler words full-text search ignores.
TEXT_SEARCH_CONFIG = "english"


class Base(DeclarativeBase):
    # Predictable constraint names, so later migrations can refer to them.
    metadata = MetaData(
        naming_convention={
            "pk": "pk_%(table_name)s",
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        }
    )


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_key: Mapped[str] = mapped_column(Text, unique=True)  # e.g. "hostel_rules"
    title: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(Text)  # See rag/ingestion.py.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    chunks: Mapped[list["Chunk"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)


class Chunk(Base):
    __tablename__ = "chunks"
    # Its index also serves lookups by document_id, the leading column.
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index"),
        Index("ix_chunks_search_words", "search_words", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    document_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("documents.id", ondelete="CASCADE")
    )
    chunk_index: Mapped[int]
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    # Vectors from different models cannot be compared, so record which made it.
    embedding_model: Mapped[str] = mapped_column(Text)
    # Filled by PostgreSQL. Codes are joined first (EC-302 -> EC302), because it would
    # split them into two words. Questions get the same treatment in rag/keywords.py.
    search_words: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            f"to_tsvector('{TEXT_SEARCH_CONFIG}'::regconfig, regexp_replace(content, "
            r"'\m([A-Za-z]{1,3})-([0-9]{1,3})\M', '\1\2', 'g'))",
            persisted=True,
        ),
        deferred=True,  # Only for searching; never needed in Python.
    )


class InboundMessage(Base):
    """A message we received, and what became of it. See services/inbox.py."""

    __tablename__ = "inbound_messages"
    __table_args__ = (
        CheckConstraint(
            "sender_user_id IS NOT NULL OR sender_phone IS NOT NULL", name="has_sender"
        ),
        CheckConstraint(
            "status IN ('received', 'processing', 'answered', 'ignored', 'failed')",
            name="known_status",
        ),
        CheckConstraint("channel IN ('whatsapp', 'telegram')", name="known_channel"),
        CheckConstraint("limited IN ('minute', 'user_day', 'bot_day')", name="known_limit"),
        # This is what makes repeated deliveries harmless.
        UniqueConstraint("channel", "external_message_id"),
        # One user's latest messages. The same expression as `SENDER` in services/history.py.
        Index(
            "ix_inbound_messages_sender",
            "channel",
            text("coalesce(sender_user_id, sender_phone)"),
            "id",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    channel: Mapped[str] = mapped_column(Text)
    # The channel's own ID. Telegram: "<chat ID>:<message ID>".
    external_message_id: Mapped[str] = mapped_column(Text)
    sender_user_id: Mapped[str | None] = mapped_column(Text)  # Telegram: the chat ID.
    sender_phone: Mapped[str | None] = mapped_column(Text)
    message_type: Mapped[str] = mapped_column(Text)
    body: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    status: Mapped[str] = mapped_column(Text, server_default="received")
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    intent: Mapped[str | None] = mapped_column(Text)  # See workflow/intent.py.
    reply_text: Mapped[str | None] = mapped_column(Text)
    reply_message_id: Mapped[str | None] = mapped_column(Text)
    human_offered: Mapped[bool] = mapped_column(server_default=false())  # In the reply.
    # Refused because of this limit; see services/limits.py. "ignored" then means: silently.
    limited: Mapped[str | None] = mapped_column(Text)
    # Emptied because the user asked for it. Deleted a day later; see services/retention.py.
    erased_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why sending failed. The code is missing if the channel didn't give one.
    failure_code: Mapped[int | None]
    failure_reason: Mapped[str | None] = mapped_column(Text)


class AnswerRecord(Base):
    """How the LLM's answer to a message was made: evidence, raw text and cost."""

    __tablename__ = "answers"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    # Not unique: after a crash, a message can be answered a second time.
    inbound_message_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("inbound_messages.id", ondelete="CASCADE"), index=True
    )
    found: Mapped[bool]  # A usable answer, or before 2.2: any answer.
    # See rag/grounding.py. Empty for answers from before the check existed.
    result: Mapped[str | None] = mapped_column(Text)
    problem: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)  # Verified quotes.
    attempts: Mapped[int]  # The tokens below are the sum of all attempts.
    raw_text: Mapped[str] = mapped_column(Text)  # The last attempt.
    # [{"source", "chunk", "score"}], best first. A copy, not a foreign key: chunks
    # are replaced when a document changes.
    passages: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    chat_model: Mapped[str] = mapped_column(Text)
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    thought_tokens: Mapped[int]
    duration_ms: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Escalation(Base):
    """A case that a person has to answer. See services/escalations.py."""

    __tablename__ = "escalations"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'sending', 'resolved')", name="known_status"),
        CheckConstraint("reason IN ('user_request', 'unconfirmed')", name="known_reason"),
        # One unfinished case per user, whatever happens at the same moment.
        Index(
            "uq_escalations_unfinished",
            "channel",
            "sender",
            unique=True,
            postgresql_where=text("status <> 'resolved'"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    # Unique: a message processed again after a crash opens no second case.
    inbound_message_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("inbound_messages.id", ondelete="CASCADE"), unique=True
    )
    channel: Mapped[str] = mapped_column(Text)
    sender: Mapped[str] = mapped_column(Text)  # The user ID, or else the phone number.
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reply_text: Mapped[str | None] = mapped_column(Text)  # Missing: closed without a reply.
    reply_message_id: Mapped[str | None] = mapped_column(Text)


class MessageDelivery(Base):
    """The latest status of a WhatsApp message we sent, from Meta's webhooks.

    A separate table, because a status can arrive before we have saved the
    reply's ID. Join on inbound_messages.reply_message_id.
    """

    __tablename__ = "message_deliveries"
    __table_args__ = (
        CheckConstraint("status IN ('sent', 'delivered', 'read', 'failed')", name="known_status"),
    )

    whatsapp_message_id: Mapped[str] = mapped_column(Text, primary_key=True)
    status: Mapped[str] = mapped_column(Text)
    status_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[int | None]
    error_detail: Mapped[str | None] = mapped_column(Text)
