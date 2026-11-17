
import json
import logging
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from collections.abc import AsyncIterator, Iterator
from datetime import datetime
from typing import Any

import httpx
from fastapi import FastAPI, Depends, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool
from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from . import agent, faces, keys, photos, providers, settings, tools, workshop
from .database import Base, SessionLocal, engine
from .models import Action, Conversation, Face, Message, Photo, PhotoFolder, WorkshopTask, utc_now
from .schemas import (
    ActionOutcomeResponse,
    ActionResponse,
    ActivityItem,
    ApiKeyUpdate,
    KeyInfo,
    ModelOption,
    ModelsResponse,
    SettingsResponse,
    SettingsUpdate,
    WorkshopContinue,
    WorkshopCreate,
    WorkshopDiff,
    WorkshopOverview,
    WorkshopTaskDetail,
    WorkshopTaskSummary,
    ConversationCreate,
    ConversationResponse,
    DiskInfo,
    DownloadsInfo,
    FaceItem,
    FaceListResponse,
    MessageCreate,
    MessageResponse,
    OverviewResponse,
    PersonCreate,
    PersonFacesAdd,
    PersonReject,
    PhotoFolderCreate,
    PhotoItem,
    PhotoPlace,
    PhotoSearchResponse,
    PhotoStatusResponse,
)
from .tools import execute_tool, fenced, truncate

logger = logging.getLogger("localai")


# --------------------------------------------------
# Database configuration
# --------------------------------------------------

def get_session() -> Iterator[Session]:
    session = SessionLocal()

    try:
        yield session
    finally:
        session.close()


# --------------------------------------------------
# Application lifecycle
# --------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create database tables when the application starts.
    Base.metadata.create_all(bind=engine)
    # Add columns that older databases are missing.
    with engine.begin() as conn:
        def add_column(table: str, column: str, ddl: str) -> None:
            columns = [row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table});").fetchall()]
            if columns and column not in columns:
                conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {ddl};")

        add_column("messages", "status", "VARCHAR(20) DEFAULT 'success'")
        add_column("messages", "steps", "TEXT")
        add_column("photos", "faces_scanned", "BOOLEAN NOT NULL DEFAULT 0")
    workshop.mark_interrupted()  # a Workshop task can't survive a restart
    # Finish any photo folder (or face search) that was still running when the app last stopped.
    with SessionLocal() as session:
        if (
            session.execute(select(PhotoFolder.id).where(PhotoFolder.needs_index.is_(True)).limit(1)).first()
            or faces.has_unscanned_photos()
        ):
            photos.start_indexing()
    yield


app = FastAPI(
    title="Local AI Assistant",
    version="1.0.0",
    lifespan=lifespan,
)


# --------------------------------------------------
# CORS configuration
# --------------------------------------------------

app.add_middleware(
    CORSMiddleware,
    # 3100: the Workshop's sandbox copy of the app, which reads from this backend for screenshots
    allow_origins=["http://localhost:3000", f"http://localhost:{workshop.PREVIEW_PORT}"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_conversation_or_404(session: Session, conversation_id: int) -> Conversation:
    conversation = session.get(Conversation, conversation_id)
    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )
    return conversation


# --------------------------------------------------
# GET /conversations
# List all conversations, newest first.
# --------------------------------------------------

@app.get(
    "/conversations",
    response_model=list[ConversationResponse],
)
def get_conversations(
    session: Session = Depends(get_session),
):
    stmt = (
        select(Conversation)
        .order_by(Conversation.created_at.desc())
    )

    return session.execute(stmt).scalars().all()


# --------------------------------------------------
# POST /conversations
# Create a new conversation.
# --------------------------------------------------

@app.post(
    "/conversations",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    data: ConversationCreate,
    session: Session = Depends(get_session),
):
    conversation = Conversation(name=data.name)

    session.add(conversation)
    session.commit()
    session.refresh(conversation)

    return conversation


# --------------------------------------------------
# GET /conversations/{conversation_id}/messages
# Retrieve conversation history, oldest first.
# --------------------------------------------------

@app.get(
    "/conversations/{conversation_id}/messages",
    response_model=list[MessageResponse],
)
def get_messages(
    conversation_id: int,
    session: Session = Depends(get_session),
):
    get_conversation_or_404(session, conversation_id)

    messages_stmt = (
        select(Message)
        .options(selectinload(Message.action))
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.asc(), Message.id.asc())
    )

    messages = session.execute(messages_stmt).scalars().all()
    return [MessageResponse.model_validate(message) for message in messages]


# --------------------------------------------------
# POST /conversations/{conversation_id}/messages        (whole reply as JSON)
# POST /conversations/{conversation_id}/messages/stream (reply as it is written)
#
# Nothing is written to the database until the model has finished, so a
# failed or stopped request leaves no stray user message behind and a retry
# cannot create a duplicate.
# --------------------------------------------------

def load_history(session: Session, conversation_id: int, new_text: str) -> list[dict[str, str]]:
    history_stmt = (
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.asc(), Message.id.asc())
    )
    history = [
        {"role": message.role, "content": message.content}
        for message in session.execute(history_stmt).scalars().all()
    ]
    history.append({"role": "user", "content": new_text})
    return history


def describe_agent_error(error: Exception) -> tuple[int, str] | None:
    """HTTP status and message for errors talking to Ollama; None for anything else."""
    if isinstance(error, agent.ModelNotInstalledError):
        return 502, f"The model {error} is not installed in Ollama. Run: ollama pull {error}"
    if isinstance(error, httpx.TimeoutException):
        return 503, "Ollama request timed out"
    if isinstance(error, httpx.RequestError):
        return 502, "Could not connect to Ollama. Check that Ollama is running."
    if isinstance(error, httpx.HTTPStatusError):
        return 502, f"Ollama returned an error (HTTP {error.response.status_code})"
    if isinstance(error, providers.ProviderError):
        return 502, str(error)
    if isinstance(error, agent.OllamaError):
        return 502, f"Ollama reported an error: {error}"
    if isinstance(error, (ValueError, KeyError, TypeError)):
        return 502, "Invalid response received from Ollama"
    return None


def save_exchange(
    conversation_id: int,
    user_text: str,
    asked_at: datetime,
    reply: agent.AgentReply,
) -> MessageResponse:
    """Save the user message and the reply together, in one transaction."""
    with SessionLocal() as session:
        user_message = Message(
            conversation_id=conversation_id,
            role="user",
            content=user_text,
            status="success",
            created_at=asked_at,
        )
        assistant_message = Message(
            conversation_id=conversation_id,
            role="assistant",
            content=reply.content,
            status="success",
            steps=json.dumps([agent.step_record(s) for s in reply.steps], ensure_ascii=False) if reply.steps else None,
        )

        if reply.action is not None:
            assistant_message.action = Action(
                conversation_id=conversation_id,
                tool_name=reply.action.tool_name,
                arguments=json.dumps(reply.action.arguments, ensure_ascii=False),
                summary=reply.action.summary,
                status="pending",
            )

        session.add_all([user_message, assistant_message])
        session.commit()
        session.refresh(assistant_message)
        return MessageResponse.model_validate(assistant_message)


@app.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageResponse,
)
async def create_message(
    conversation_id: int,
    data: MessageCreate,
    session: Session = Depends(get_session),
):
    get_conversation_or_404(session, conversation_id)
    history = load_history(session, conversation_id, data.content)
    asked_at = utc_now()

    try:
        reply = await agent.run_turn(history)
    except Exception as error:
        described = describe_agent_error(error)
        if described is None:
            raise
        raise HTTPException(status_code=described[0], detail=described[1])

    return save_exchange(conversation_id, data.content, asked_at, reply)


def ndjson(event: dict[str, Any]) -> bytes:
    return (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8")


@app.post("/conversations/{conversation_id}/messages/stream")
async def stream_message(
    conversation_id: int,
    data: MessageCreate,
    session: Session = Depends(get_session),
):
    """
    Newline-delimited JSON events: delta, thinking, step_start, step (see
    agent.stream_turn), then exactly one of
      {"type": "done", "message": <MessageResponse>}
      {"type": "error", "status": <HTTP status>, "detail": <text>}
    If the client disconnects (the Stop button), nothing is saved.
    """
    get_conversation_or_404(session, conversation_id)
    history = load_history(session, conversation_id, data.content)
    asked_at = utc_now()

    async def events() -> AsyncIterator[bytes]:
        try:
            async for event in agent.stream_turn(history):
                if event["type"] == "reply":
                    message = save_exchange(conversation_id, data.content, asked_at, event["reply"])
                    yield ndjson({"type": "done", "message": message.model_dump(mode="json")})
                else:
                    yield ndjson(event)
        except Exception as error:
            described = describe_agent_error(error)
            if described is None:
                logger.exception("Unexpected error while answering")
                described = (500, "Something went wrong in the backend. Check the backend window for details.")
            yield ndjson({"type": "error", "status": described[0], "detail": described[1]})

    return StreamingResponse(
        events(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store"},
    )


# --------------------------------------------------
# POST /actions/{action_id}/approve and /cancel
# Run or drop an action the model proposed. Each action runs at most once.
# --------------------------------------------------

def claim_pending_action(session: Session, action_id: int, new_status: str) -> Action:
    action = session.get(Action, action_id)
    if action is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found")

    # Only one request can move the action out of "pending", even with double clicks.
    claimed = session.execute(
        update(Action)
        .where(Action.id == action_id, Action.status == "pending")
        .values(status=new_status)
    ).rowcount
    session.commit()

    if claimed != 1:
        session.refresh(action)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This action was already handled (status: {action.status}).",
        )

    session.refresh(action)
    return action


def finish_action(session: Session, action: Action, reply_text: str) -> ActionOutcomeResponse:
    action.resolved_at = utc_now()
    message = Message(
        conversation_id=action.conversation_id,
        role="assistant",
        content=reply_text,
        status="success",
    )
    session.add(message)
    session.commit()
    session.refresh(action)
    session.refresh(message)

    return ActionOutcomeResponse(
        action=ActionResponse.model_validate(action),
        message=MessageResponse.model_validate(message),
    )


@app.post(
    "/actions/{action_id}/approve",
    response_model=ActionOutcomeResponse,
)
def approve_action(
    action_id: int,
    session: Session = Depends(get_session),
):
    action = claim_pending_action(session, action_id, "running")

    result = execute_tool(action.tool_name, json.loads(action.arguments))

    action.status = "done" if result.ok else "failed"
    action.result = result.output
    heading = "**Done.**" if result.ok else "**That didn't work.** Nothing else was changed."
    body = fenced(truncate(result.output, max_lines=60, max_chars=6000), "text")
    return finish_action(session, action, f"{heading}\n\n{body}")


@app.post(
    "/actions/{action_id}/cancel",
    response_model=ActionOutcomeResponse,
)
def cancel_action(
    action_id: int,
    session: Session = Depends(get_session),
):
    action = claim_pending_action(session, action_id, "cancelled")
    return finish_action(session, action, "Cancelled. Nothing was changed.")


# --------------------------------------------------
# GET /overview
# What the home screen shows: Downloads, disk space, approvals.
# --------------------------------------------------

def action_title(action: Action) -> str:
    """A short label for the home screen, e.g. "Write notes.txt" or "Run Get-Date"."""
    try:
        arguments = json.loads(action.arguments)
    except json.JSONDecodeError:
        arguments = {}
    path = str(arguments.get("path") or "")
    command = " ".join(str(arguments.get("command") or "").split())

    if action.tool_name == "write_file" and path:
        return f"Write {Path(path).name}"
    if action.tool_name == "edit_file" and path:
        return f"Edit {Path(path).name}"
    if action.tool_name == "run_command" and command:
        return f"Run {command if len(command) <= 60 else command[:59] + '…'}"
    if action.tool_name == "organize_downloads":
        return "Organize Downloads"
    if action.tool_name == "undo_organize":
        return "Undo Downloads organization"
    if action.tool_name == "sort_photos":
        return "Sort photos"

    lines = action.summary.strip().splitlines()
    first = lines[0] if lines else action.tool_name
    return first.replace("**", "").replace("`", "").rstrip(":").strip()


def activity_item(action: Action) -> ActivityItem:
    return ActivityItem(
        id=action.id,
        conversation_id=action.conversation_id,
        tool_name=action.tool_name,
        title=action_title(action),
        status=action.status,
        created_at=action.created_at,
    )


@app.get("/overview", response_model=OverviewResponse)
def get_overview(session: Session = Depends(get_session)):
    downloads = None
    try:
        folder = tools.DEFAULT_DOWNLOADS
        if folder.exists():
            waiting = sum(1 for path in folder.iterdir() if tools.is_file_ready(path, min_age_seconds=0))
            downloads = DownloadsInfo(path=str(folder), waiting=waiting)
    except OSError:
        logger.warning("Could not read the Downloads folder", exc_info=True)

    disk = None
    try:
        drive = Path.home().anchor or "/"
        usage = shutil.disk_usage(drive)
        disk = DiskInfo(path=drive, free_bytes=usage.free, total_bytes=usage.total)
    except OSError:
        logger.warning("Could not read disk usage", exc_info=True)

    waiting_actions = session.execute(
        select(Action).where(Action.status == "pending").order_by(Action.created_at.asc(), Action.id.asc()).limit(5)
    ).scalars().all()
    recent_actions = session.execute(
        select(Action).order_by(Action.created_at.desc(), Action.id.desc()).limit(6)
    ).scalars().all()

    return OverviewResponse(
        model=agent.MODEL,
        downloads=downloads,
        disk=disk,
        waiting=[activity_item(a) for a in waiting_actions],
        recent=[activity_item(a) for a in recent_actions],
    )


# --------------------------------------------------
# /photos: folders to index, search, thumbnails
# The user picks folders here; the assistant only searches what is indexed.
# --------------------------------------------------

def photo_status_response(session: Session) -> PhotoStatusResponse:
    return PhotoStatusResponse.model_validate(photos.summary(session))


def get_photo_or_404(session: Session, photo_id: int) -> Photo:
    photo = session.get(Photo, photo_id)
    if photo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Photo not found")
    return photo


@app.get("/photos/status", response_model=PhotoStatusResponse)
def photo_status(session: Session = Depends(get_session)):
    return photo_status_response(session)


@app.post("/photos/folders", response_model=PhotoStatusResponse, status_code=status.HTTP_201_CREATED)
def add_photo_folder(data: PhotoFolderCreate, session: Session = Depends(get_session)):
    try:
        photos.add_folder(session, data.path)
    except photos.PhotoError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error))
    photos.start_indexing()
    return photo_status_response(session)


@app.delete("/photos/folders/{folder_id}", response_model=PhotoStatusResponse)
def remove_photo_folder(folder_id: int, session: Session = Depends(get_session)):
    """Removes the folder from photo search. The photos themselves are not touched."""
    try:
        photos.remove_folder(session, folder_id)
    except photos.PhotoError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))
    return photo_status_response(session)


@app.post("/photos/reindex", response_model=PhotoStatusResponse)
def reindex_photos(session: Session = Depends(get_session)):
    """Look for new, changed and deleted photos in every folder."""
    session.execute(update(PhotoFolder).values(needs_index=True))
    session.commit()
    photos.start_indexing()
    return photo_status_response(session)


@app.get("/photos/search", response_model=PhotoSearchResponse)
def search_photos(
    place: str | None = None,
    year: int | None = None,
    month: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    person: str | None = None,
    limit: int = 60,
    offset: int = 0,
    session: Session = Depends(get_session),
):
    try:
        total, found = photos.search(session, place, year, month, date_from, date_to, limit, offset, person)
    except photos.PhotoError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error))
    return PhotoSearchResponse(total=total, photos=[PhotoItem(**photos.photo_item(p)) for p in found])


@app.get("/photos/places", response_model=list[PhotoPlace])
def photo_places(session: Session = Depends(get_session)):
    return photos.top_places(session)


def photo_image(photo_id: int, kind: str, session: Session) -> FileResponse:
    photo = get_photo_or_404(session, photo_id)
    try:
        path = photos.cached_image(photo, kind)
    except photos.PhotoError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))
    except OSError:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="This photo could not be opened.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@app.get("/photos/{photo_id}/thumbnail")
def photo_thumbnail(photo_id: int, session: Session = Depends(get_session)):
    return photo_image(photo_id, "thumbnail", session)


@app.get("/photos/{photo_id}/preview")
def photo_preview(photo_id: int, session: Session = Depends(get_session)):
    return photo_image(photo_id, "preview", session)


# --------------------------------------------------
# /photos/faces and /photos/people: recognizing people, on this PC
# --------------------------------------------------

@app.post("/photos/faces/setup", response_model=PhotoStatusResponse)
def setup_faces(session: Session = Depends(get_session)):
    """Download the face models once (about 39 MB from OpenCV's model library), then find faces."""
    try:
        if faces.models_ready():
            photos.start_indexing()
        else:
            faces.start_model_download()
    except faces.FaceError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))
    return photo_status_response(session)


@app.get("/photos/faces", response_model=FaceListResponse)
def list_faces(limit: int = 60, offset: int = 0, session: Session = Depends(get_session)):
    """Faces not matched to anyone yet, biggest first, for picking a few faces of a person."""
    total, found = faces.face_candidates(session, limit, offset)
    return FaceListResponse(total=total, faces=[FaceItem(id=f.id, photo_id=f.photo_id) for f in found])


@app.get("/photos/faces/{face_id}/crop")
def face_crop(face_id: int, session: Session = Depends(get_session)):
    face = session.get(Face, face_id)
    if face is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Face not found")
    photo = get_photo_or_404(session, face.photo_id)
    try:
        path = faces.face_crop(face, photo, photos.CACHE_DIR)
    except faces.FaceError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))
    except OSError:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="This photo could not be opened.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


def people_change(change, session: Session) -> PhotoStatusResponse:
    try:
        change()
    except faces.FaceError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error))
    return photo_status_response(session)


@app.post("/photos/people", response_model=PhotoStatusResponse, status_code=status.HTTP_201_CREATED)
def create_person(data: PersonCreate, session: Session = Depends(get_session)):
    return people_change(lambda: faces.create_person(session, data.name, data.face_ids, data.is_me), session)


@app.post("/photos/people/{person_id}/faces", response_model=PhotoStatusResponse)
def add_person_faces(person_id: int, data: PersonFacesAdd, session: Session = Depends(get_session)):
    return people_change(lambda: faces.add_faces(session, person_id, data.face_ids), session)


@app.post("/photos/people/{person_id}/reject", response_model=PhotoStatusResponse)
def reject_person_photo(person_id: int, data: PersonReject, session: Session = Depends(get_session)):
    """"Not them": this photo is not of that person."""
    return people_change(lambda: faces.reject_photo(session, person_id, data.photo_id), session)


@app.delete("/photos/people/{person_id}", response_model=PhotoStatusResponse)
def delete_person(person_id: int, session: Session = Depends(get_session)):
    """Forgets the person. Photos are not touched."""
    return people_change(lambda: faces.delete_person(session, person_id), session)


@app.post("/photos/{photo_id}/reveal", status_code=status.HTTP_204_NO_CONTENT)
def reveal_photo(photo_id: int, session: Session = Depends(get_session)):
    """Opens File Explorer with the photo selected."""
    photo = get_photo_or_404(session, photo_id)
    try:
        photos.reveal_in_explorer(photo)
    except photos.PhotoError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------
# /settings and /models: internet access, which AI answers, API keys
# --------------------------------------------------

def settings_response(session: Session) -> SettingsResponse:
    values = settings.get_all(session)
    provider, model = agent.current_choice()
    return SettingsResponse(
        internet=bool(values["internet"]),
        provider=provider,
        model=model,
        label=providers.model_label(provider, model),
        local=providers.PROVIDERS.get(provider, {}).get("local", True),
        keys={name: KeyInfo(**keys.info(name)) for name in keys.KEY_ENV},
    )


@app.get("/settings", response_model=SettingsResponse)
def get_settings(session: Session = Depends(get_session)):
    return settings_response(session)


@app.put("/settings", response_model=SettingsResponse)
def update_settings(data: SettingsUpdate, session: Session = Depends(get_session)):
    changes: dict[str, Any] = {}
    if data.internet is not None:
        changes["internet"] = data.internet
    if data.provider is not None:
        if data.provider not in providers.PROVIDERS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown AI provider.")
        key_name = providers.PROVIDERS[data.provider]["key"]
        if key_name and not keys.get(key_name):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Add your Google AI Studio key first (Settings → API keys).",
            )
        changes["provider"] = data.provider
        changes["model"] = data.model.strip() if data.model and data.model.strip() else None
    elif data.model is not None:
        changes["model"] = data.model.strip() or None
    settings.update(session, changes)
    return settings_response(session)


@app.put("/settings/keys/{name}", response_model=SettingsResponse)
def save_api_key(name: str, data: ApiKeyUpdate, session: Session = Depends(get_session)):
    """Saves the key in Windows Credential Manager. It is never sent back to the browser."""
    try:
        keys.save(name, data.key)
    except keys.KeyError_ as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error))
    return settings_response(session)


@app.delete("/settings/keys/{name}", response_model=SettingsResponse)
def remove_api_key(name: str, session: Session = Depends(get_session)):
    try:
        keys.remove(name)
    except keys.KeyError_ as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error))
    provider, _ = agent.current_choice()
    if providers.PROVIDERS.get(provider, {}).get("key") == name and not keys.get(name):
        settings.update(session, {"provider": "ollama", "model": None})  # back to the local model
    return settings_response(session)


@app.get("/models", response_model=ModelsResponse)
async def list_models():
    """Models to choose from: the ones installed in Ollama, plus Gemini models when a Google key is set."""
    options: list[ModelOption] = []
    problems: list[str] = []

    try:
        for item in await agent.list_ollama_models():
            size = item.get("size")
            options.append(ModelOption(
                provider="ollama",
                id=item["name"],
                label=providers.model_label("ollama", item["name"]),
                local=True,
                detail=f"{size / 1e9:.1f} GB" if isinstance(size, (int, float)) else None,
            ))
    except (httpx.HTTPError, ValueError):
        problems.append("Ollama is not reachable, so models on this PC can't be listed. Is Ollama running?")

    google_key = keys.get("google")
    if google_key:
        try:
            for model_id in await providers.list_gemini_models(google_key):
                options.append(ModelOption(
                    provider="gemini", id=model_id, label=providers.model_label("gemini", model_id), local=False,
                ))
        except providers.ProviderError as error:
            problems.append(str(error))
        except (httpx.HTTPError, ValueError):
            problems.append("Could not reach Google to list Gemini models.")

    provider, model = await run_in_threadpool(agent.current_choice)
    current = ModelOption(
        provider=provider,
        id=model,
        label=providers.model_label(provider, model),
        local=providers.PROVIDERS.get(provider, {}).get("local", True),
    )
    if not any(o.provider == provider and o.id == model for o in options):
        options.insert(0, current)  # keep the current choice selectable even if it is not listed
    return ModelsResponse(current=current, options=options, problems=problems)


# --------------------------------------------------
# /workshop: the assistant improves its own app in a sandbox
# --------------------------------------------------

def _workshop_summary(task: WorkshopTask) -> WorkshopTaskSummary:
    return WorkshopTaskSummary(
        id=task.id, title=task.title, status=task.status, model=task.model,
        created_at=task.created_at, finished_at=task.finished_at,
    )


def _workshop_detail(session: Session, task_id: int) -> WorkshopTaskDetail:
    task = session.get(WorkshopTask, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    session.refresh(task)  # the background run updates it from another session
    return WorkshopTaskDetail(
        **_workshop_summary(task).model_dump(),
        request=task.request,
        provider=task.provider,
        branch=task.branch,
        summary=task.summary,
        error=task.error,
        steps=json.loads(task.steps or "[]"),
        checks=json.loads(task.checks) if task.checks else None,
        screenshots=json.loads(task.screenshots or "[]"),
        can_continue=workshop.can_continue(task),
        can_update=workshop.is_behind(task),
    )


def _workshop_action(change, task_id: int, session: Session) -> WorkshopTaskDetail:
    try:
        change(task_id)
    except workshop.WorkshopError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))
    return _workshop_detail(session, task_id)


@app.get("/workshop", response_model=WorkshopOverview)
def workshop_overview(session: Session = Depends(get_session)):
    tasks = session.execute(select(WorkshopTask).order_by(WorkshopTask.id.desc()).limit(30)).scalars().all()
    return WorkshopOverview(
        tasks=[_workshop_summary(t) for t in tasks],
        running=workshop.running_task_id(),
        dirty=workshop.project_is_dirty(),
        browser=workshop.find_browser() is not None,
    )


@app.post("/workshop/tasks", response_model=WorkshopTaskDetail, status_code=status.HTTP_201_CREATED)
def start_workshop_task(data: WorkshopCreate, session: Session = Depends(get_session)):
    """Starting a task is the user's approval for edits inside the sandbox. Nothing else changes until Deploy."""
    try:
        task_id = workshop.start_task(data.request)
    except workshop.WorkshopError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))
    return _workshop_detail(session, task_id)


@app.get("/workshop/tasks/{task_id}", response_model=WorkshopTaskDetail)
def get_workshop_task(task_id: int, session: Session = Depends(get_session)):
    return _workshop_detail(session, task_id)


@app.get("/workshop/tasks/{task_id}/diff", response_model=WorkshopDiff)
def workshop_task_diff(task_id: int):
    try:
        return workshop.diff(task_id)
    except workshop.WorkshopError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))


@app.post("/workshop/tasks/{task_id}/continue", response_model=WorkshopTaskDetail)
def continue_workshop_task(task_id: int, data: WorkshopContinue, session: Session = Depends(get_session)):
    """Keep working on a failed or stopped task in its sandbox, with what went wrong and optional new instructions."""
    try:
        workshop.continue_task(task_id, data.instructions)
    except workshop.WorkshopError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))
    return _workshop_detail(session, task_id)


@app.post("/workshop/tasks/{task_id}/update", response_model=WorkshopTaskDetail)
def update_workshop_task(task_id: int, session: Session = Depends(get_session)):
    """Combine a finished task with the latest version of the app (it changed since the task started), then check
    it again. Clashing code goes to the model to sort out. The app itself is not changed until Deploy."""
    return _workshop_action(workshop.update_task, task_id, session)


@app.post("/workshop/tasks/{task_id}/stop", response_model=WorkshopTaskDetail)
def stop_workshop_task(task_id: int, session: Session = Depends(get_session)):
    return _workshop_action(workshop.stop_task, task_id, session)


@app.post("/workshop/tasks/{task_id}/deploy", response_model=WorkshopTaskDetail)
def deploy_workshop_task(task_id: int, session: Session = Depends(get_session)):
    """Merges the task's commit into the app. The running app reloads with the change."""
    return _workshop_action(workshop.deploy, task_id, session)


@app.post("/workshop/tasks/{task_id}/rollback", response_model=WorkshopTaskDetail)
def rollback_workshop_task(task_id: int, session: Session = Depends(get_session)):
    return _workshop_action(workshop.rollback, task_id, session)


@app.post("/workshop/tasks/{task_id}/discard", response_model=WorkshopTaskDetail)
def discard_workshop_task(task_id: int, session: Session = Depends(get_session)):
    return _workshop_action(workshop.discard, task_id, session)


@app.get("/workshop/tasks/{task_id}/screenshots/{name}")
def workshop_screenshot(task_id: int, name: str):
    try:
        path = workshop.screenshot_path(task_id, name)
    except workshop.WorkshopError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})


# --------------------------------------------------
# GET /health
# Basic application health check.
# --------------------------------------------------

@app.get("/health")
def health_check():
    provider, model = agent.current_choice()
    return {
        "status": "ok",
        "model": model,
        "provider": provider,
        "label": providers.model_label(provider, model),
        "local": providers.PROVIDERS.get(provider, {}).get("local", True),
    }
