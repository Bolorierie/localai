import json
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

class ConversationCreate(BaseModel):
    name: str | None = Field(default="New Conversation")

class ConversationResponse(BaseModel):
    id: int
    name: str | None = None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)

class MessageCreate(BaseModel):
    content: str = Field(min_length=1)

class ActionResponse(BaseModel):
    id: int
    tool_name: str
    summary: str
    status: str
    result: str | None = None
    model_config = ConfigDict(from_attributes=True)

class PhotoItem(BaseModel):
    id: int
    name: str
    taken_at: str | None = None  # "YYYY-MM-DD HH:MM" as the camera recorded it
    date_source: str | None = None  # "camera" or "file"
    place: str | None = None
    region: str | None = None
    country: str | None = None

class StepResponse(BaseModel):
    """A read-only tool the assistant ran on its own while answering."""
    tool_name: str
    arguments: dict[str, Any]
    ok: bool
    output: str
    photos: list[PhotoItem] = []

class MessageResponse(BaseModel):
    id: int
    conversation_id: int
    role: str
    content: str
    created_at: datetime
    action: ActionResponse | None = None
    steps: list[StepResponse] = []
    model_config = ConfigDict(from_attributes=True)

    @field_validator("steps", mode="before")
    @classmethod
    def load_steps(cls, value: Any) -> Any:
        # Stored as a JSON string in the database.
        if value is None:
            return []
        if isinstance(value, str):
            return json.loads(value)
        return value

class ActivityItem(BaseModel):
    """An approval request, for the home screen."""
    id: int
    conversation_id: int
    tool_name: str
    title: str
    status: str
    created_at: datetime

class DownloadsInfo(BaseModel):
    path: str
    waiting: int  # files at the top of Downloads that are not sorted into folders yet

class DiskInfo(BaseModel):
    path: str
    free_bytes: int
    total_bytes: int

class OverviewResponse(BaseModel):
    model: str
    downloads: DownloadsInfo | None
    disk: DiskInfo | None
    waiting: list[ActivityItem]  # pending approvals, oldest first
    recent: list[ActivityItem]  # latest approval requests of any status

class PhotoFolderCreate(BaseModel):
    path: str = Field(min_length=1)

class PhotoFolderResponse(BaseModel):
    id: int
    path: str
    photo_count: int
    needs_index: bool
    last_indexed_at: datetime | None = None

class PhotoYear(BaseModel):
    year: int
    count: int

class FaceStatus(BaseModel):
    opencv: bool  # OpenCV installed
    models_ready: bool  # face models downloaded
    downloading: bool
    downloaded_bytes: int
    download_bytes: int
    download_error: str | None = None
    faces_found: int
    photos_scanned: int
    photos_total: int

class PersonResponse(BaseModel):
    id: int
    name: str
    is_me: bool
    photo_count: int
    cover_face_id: int | None = None

class PhotoStatusResponse(BaseModel):
    indexing: bool
    phase: str = "files"  # "files" or "faces"
    current_folder: str | None = None
    scanned: int
    total: int
    error: str | None = None
    photos: int
    with_location: int
    with_camera_date: int
    folders: list[PhotoFolderResponse]
    suggested: list[str]  # common folders that exist and are not added yet
    years: list[PhotoYear]
    place_names: bool  # offline place lookup installed
    heic: bool  # iPhone .heic photos supported
    faces: FaceStatus
    people: list[PersonResponse]

class FaceItem(BaseModel):
    id: int
    photo_id: int

class FaceListResponse(BaseModel):
    total: int
    faces: list[FaceItem]

class PersonCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    face_ids: list[int] = Field(min_length=1)
    is_me: bool = False

class PersonFacesAdd(BaseModel):
    face_ids: list[int] = Field(min_length=1)

class PersonReject(BaseModel):
    photo_id: int

class PhotoPlace(BaseModel):
    place: str
    region: str | None = None
    country: str | None = None
    count: int

class PhotoSearchResponse(BaseModel):
    total: int
    photos: list[PhotoItem]

class KeyInfo(BaseModel):
    """Never the key itself: whether one is set, where from, and its last 4 characters."""
    set: bool
    source: str | None = None  # "saved" (Credential Manager) or "environment"
    hint: str | None = None

class SettingsResponse(BaseModel):
    internet: bool
    provider: str  # "ollama" or "gemini"
    model: str
    label: str  # e.g. "Gemini 2.5 Flash"
    local: bool  # True: runs on this PC
    keys: dict[str, KeyInfo]

class SettingsUpdate(BaseModel):
    internet: bool | None = None
    provider: str | None = None
    model: str | None = Field(default=None, max_length=100)

class ApiKeyUpdate(BaseModel):
    key: str = Field(min_length=1, max_length=300)

class ModelOption(BaseModel):
    provider: str
    id: str
    label: str
    local: bool
    detail: str | None = None  # e.g. "6.6 GB"

class ModelsResponse(BaseModel):
    current: ModelOption
    options: list[ModelOption]
    problems: list[str]  # e.g. "Ollama is not reachable"

class WorkshopCreate(BaseModel):
    request: str = Field(min_length=5, max_length=4000)

class WorkshopScreenshot(BaseModel):
    name: str
    label: str

class WorkshopTaskSummary(BaseModel):
    id: int
    title: str
    status: str
    model: str | None = None
    created_at: datetime
    finished_at: datetime | None = None

class WorkshopTaskDetail(WorkshopTaskSummary):
    request: str
    provider: str | None = None
    branch: str | None = None
    summary: str | None = None
    error: str | None = None
    steps: list[StepResponse]
    checks: dict[str, Any] | None = None
    screenshots: list[WorkshopScreenshot]
    can_continue: bool = False  # failed or stopped, and its sandbox still exists
    can_update: bool = False  # ready, but made from an older version of the app, so Deploy may clash

class WorkshopContinue(BaseModel):
    instructions: str = Field(default="", max_length=2000)

class WorkshopOverview(BaseModel):
    tasks: list[WorkshopTaskSummary]
    running: int | None = None
    dirty: bool  # the project has uncommitted changes (not part of a new sandbox)
    browser: bool  # Edge or Chrome found for screenshots

class WorkshopFileChange(BaseModel):
    path: str
    added: int
    removed: int

class WorkshopDiff(BaseModel):
    files: list[WorkshopFileChange]
    patch: str

class ActionOutcomeResponse(BaseModel):
    """Returned after approving or cancelling: the updated action and the new reply."""
    action: ActionResponse
    message: MessageResponse
