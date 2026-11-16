
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Float,
    Integer,
    LargeBinary,
    String,
    Text,
    DateTime,
    CheckConstraint,
    ForeignKey,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
        default="New Conversation",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
    )

    messages: Mapped[list["Message"]] = relationship(
        "Message",
        back_populates="conversation",
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("conversations.id"),
        nullable=False,
    )
    # Messages are only saved once a request succeeds, so new rows are always
    # "success". Older databases may contain rows marked "pending".
    status: Mapped[str | None] = mapped_column(String(20), default="success")
    role: Mapped[str] = mapped_column(
        String,
        nullable=False,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # JSON list of the read-only tool steps the assistant took before this reply.
    steps: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
    )

    conversation: Mapped["Conversation"] = relationship(
        "Conversation",
        back_populates="messages",
    )

    # Set when this assistant message proposes an action that needs approval.
    action: Mapped["Action | None"] = relationship(
        "Action",
        back_populates="message",
        uselist=False,
    )

    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')"),
    )


ACTION_STATUSES = ("pending", "running", "done", "failed", "cancelled")


class Action(Base):
    """A tool call that changes something and waits for the user's approval."""

    __tablename__ = "actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("conversations.id"),
        nullable=False,
    )
    message_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("messages.id"),
        nullable=False,
        unique=True,
    )
    tool_name: Mapped[str] = mapped_column(String, nullable=False)
    arguments: Mapped[str] = mapped_column(Text, nullable=False)  # JSON object
    summary: Mapped[str] = mapped_column(Text, nullable=False)  # Markdown shown to the user
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    message: Mapped["Message"] = relationship(
        "Message",
        back_populates="action",
    )

    __table_args__ = (
        CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in ACTION_STATUSES) + ")"
        ),
    )


class WorkshopTask(Base):
    """A change the assistant makes to its own app in a sandbox, for the user to deploy or discard."""

    __tablename__ = "workshop_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    # running, checking, ready, failed, stopped, deployed, rolled_back, discarded
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    provider: Mapped[str | None] = mapped_column(String, nullable=True)
    model: Mapped[str | None] = mapped_column(String, nullable=True)
    branch: Mapped[str | None] = mapped_column(String, nullable=True)
    sandbox_path: Mapped[str | None] = mapped_column(String, nullable=True)
    base_commit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    result_commit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    merge_commit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    deployed_from: Mapped[str | None] = mapped_column(String(64), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    steps: Mapped[str] = mapped_column(Text, nullable=False, default="[]")  # JSON list
    checks: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON
    screenshots: Mapped[str] = mapped_column(Text, nullable=False, default="[]")  # JSON list
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deployed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AppSetting(Base):
    """One user setting, stored as JSON (see settings.py for the list)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)


class PhotoFolder(Base):
    """A folder the user chose to include in photo search. Files are only read, never changed."""

    __tablename__ = "photo_folders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    path: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    last_indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    needs_index: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    photo_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Photo(Base):
    """Where and when a photo was taken, read from the photo's own EXIF data."""

    __tablename__ = "photos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    folder_id: Mapped[int] = mapped_column(Integer, ForeignKey("photo_folders.id"), nullable=False, index=True)
    path: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    modified_at: Mapped[float] = mapped_column(Float, nullable=False)  # file mtime, to skip unchanged files
    # Camera time as the camera recorded it (local time, no timezone), or the
    # file's date when the photo has none; date_source says which.
    taken_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    date_source: Mapped[str | None] = mapped_column(String(10), nullable=True)  # "camera" | "file"
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    place: Mapped[str | None] = mapped_column(String, nullable=True, index=True)  # nearest town or district
    region: Mapped[str | None] = mapped_column(String, nullable=True)  # province / state
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True, index=True)
    country: Mapped[str | None] = mapped_column(String, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    faces_scanned: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Person(Base):
    """Someone the user taught the app to recognize, from a few faces they picked."""

    __tablename__ = "people"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    is_me: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # "photos of me"
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Face(Base):
    """A face found in a photo. The embedding is 128 numbers that are close together for the same person."""

    __tablename__ = "faces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    photo_id: Mapped[int] = mapped_column(Integer, ForeignKey("photos.id"), nullable=False, index=True)
    # Box as fractions of the upright photo's width and height.
    x: Mapped[float] = mapped_column(Float, nullable=False)
    y: Mapped[float] = mapped_column(Float, nullable=False)
    w: Mapped[float] = mapped_column(Float, nullable=False)
    h: Mapped[float] = mapped_column(Float, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)  # how sure the detector is that this is a face
    embedding: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)  # 128 float32, unit length
    person_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("people.id"), nullable=True, index=True)
    is_reference: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # picked by the user
    match_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    # The user said this face is not that person; never match it to them again.
    rejected_person_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
