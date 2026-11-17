import type {
  Action,
  ActionDecision,
  ActionOutcome,
  ActionStatus,
  ActivityItem,
  AppSettings,
  Conversation,
  FaceItem,
  FaceStatus,
  Health,
  KeyInfo,
  Message,
  ModelList,
  ModelOption,
  Overview,
  Person,
  PhotoFolder,
  PhotoItem,
  PhotoPlace,
  PhotoSearch,
  PhotoStatus,
  Step,
  StreamEvent,
  WorkshopDiff,
  WorkshopOverview,
  WorkshopStatus,
  WorkshopTask,
  WorkshopTaskSummary,
} from "./types";

export const API_BASE_URL = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "").replace(/\/+$/, "");

const SHORT_TIMEOUT_MS = 15_000;
// A reply that uses several tools can take minutes on a slow PC. The Stop button ends it sooner.
const STREAM_TIMEOUT_MS = 600_000;
// Approved actions can scan big folders or run a command for up to 25 s.
const ACTION_TIMEOUT_MS = 150_000;

const ACTION_STATUSES: readonly ActionStatus[] = ["pending", "running", "done", "failed", "cancelled"];

export type ApiErrorKind = "network" | "timeout" | "http" | "invalid" | "stopped";

export class ApiError extends Error {
  kind: ApiErrorKind;
  status?: number;

  constructor(kind: ApiErrorKind, message: string, status?: number) {
    super(message);
    this.name = "ApiError";
    this.kind = kind;
    this.status = status;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function parseConversation(value: unknown): Conversation {
  if (
    isRecord(value) &&
    typeof value.id === "number" &&
    typeof value.name === "string" &&
    typeof value.created_at === "string"
  ) {
    return { id: value.id, name: value.name, created_at: value.created_at };
  }
  throw new Error("Invalid conversation");
}

function parseAction(value: unknown): Action {
  if (
    isRecord(value) &&
    typeof value.id === "number" &&
    typeof value.tool_name === "string" &&
    typeof value.summary === "string" &&
    ACTION_STATUSES.includes(value.status as ActionStatus) &&
    (value.result === null || value.result === undefined || typeof value.result === "string")
  ) {
    return {
      id: value.id,
      tool_name: value.tool_name,
      summary: value.summary,
      status: value.status as ActionStatus,
      result: typeof value.result === "string" ? value.result : null,
    };
  }
  throw new Error("Invalid action");
}

const optionalString = (value: unknown): string | null => (typeof value === "string" ? value : null);

function parsePhoto(value: unknown): PhotoItem {
  if (isRecord(value) && typeof value.id === "number" && typeof value.name === "string") {
    return {
      id: value.id,
      name: value.name,
      taken_at: optionalString(value.taken_at),
      date_source: value.date_source === "camera" || value.date_source === "file" ? value.date_source : null,
      place: optionalString(value.place),
      region: optionalString(value.region),
      country: optionalString(value.country),
    };
  }
  throw new Error("Invalid photo");
}

function parseStep(value: unknown): Step {
  if (
    isRecord(value) &&
    typeof value.tool_name === "string" &&
    isRecord(value.arguments) &&
    typeof value.ok === "boolean" &&
    typeof value.output === "string"
  ) {
    return {
      tool_name: value.tool_name,
      arguments: value.arguments,
      ok: value.ok,
      output: value.output,
      photos: Array.isArray(value.photos) ? value.photos.map(parsePhoto) : [],
    };
  }
  throw new Error("Invalid step");
}

function parseMessage(value: unknown): Message {
  if (
    isRecord(value) &&
    typeof value.id === "number" &&
    typeof value.conversation_id === "number" &&
    (value.role === "user" || value.role === "assistant") &&
    typeof value.content === "string" &&
    typeof value.created_at === "string"
  ) {
    return {
      id: value.id,
      conversation_id: value.conversation_id,
      role: value.role,
      content: value.content,
      created_at: value.created_at,
      action: value.action == null ? null : parseAction(value.action),
      steps: Array.isArray(value.steps) ? value.steps.map(parseStep) : [],
    };
  }
  throw new Error("Invalid message");
}

function parseOutcome(value: unknown): ActionOutcome {
  if (isRecord(value)) {
    return { action: parseAction(value.action), message: parseMessage(value.message) };
  }
  throw new Error("Invalid action outcome");
}

function parseList<T>(parseItem: (value: unknown) => T) {
  return (value: unknown): T[] => {
    if (!Array.isArray(value)) throw new Error("Expected an array");
    return value.map(parseItem);
  };
}

function parseHealth(value: unknown): Health {
  if (isRecord(value) && typeof value.status === "string") {
    const model = typeof value.model === "string" ? value.model : "";
    return {
      status: value.status,
      model,
      label: typeof value.label === "string" ? value.label : model,
      local: value.local !== false,
    };
  }
  throw new Error("Invalid health response");
}

async function readDetail(res: Response): Promise<string> {
  try {
    const body: unknown = await res.json();
    if (isRecord(body) && typeof body.detail === "string") return body.detail;
  } catch {
    // Body was not JSON; fall through.
  }
  return res.statusText || `HTTP ${res.status}`;
}

async function request<T>(
  path: string,
  parse: (value: unknown) => T,
  options: { method?: "GET" | "POST" | "PUT" | "DELETE"; body?: unknown; timeoutMs?: number } = {},
): Promise<T> {
  if (!API_BASE_URL) {
    throw new ApiError("network", "NEXT_PUBLIC_API_BASE_URL is not configured.");
  }

  const { method = "GET", body, timeoutMs = SHORT_TIMEOUT_MS } = options;
  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}${path}`, {
      method,
      cache: "no-store",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "TimeoutError") {
      throw new ApiError("timeout", "The request timed out.");
    }
    throw new ApiError("network", "Could not reach the backend.");
  }

  if (!res.ok) {
    throw new ApiError("http", await readDetail(res), res.status);
  }
  if (res.status === 204) return parse(undefined);

  let json: unknown;
  try {
    json = await res.json();
  } catch {
    throw new ApiError("invalid", "The backend returned a response that is not valid JSON.");
  }

  try {
    return parse(json);
  } catch {
    throw new ApiError("invalid", "The backend returned an unexpected response shape.");
  }
}

export const getHealth = () => request("/health", parseHealth);

function parseActivity(value: unknown): ActivityItem {
  if (
    isRecord(value) &&
    typeof value.id === "number" &&
    typeof value.conversation_id === "number" &&
    typeof value.tool_name === "string" &&
    typeof value.title === "string" &&
    ACTION_STATUSES.includes(value.status as ActionStatus) &&
    typeof value.created_at === "string"
  ) {
    return {
      id: value.id,
      conversation_id: value.conversation_id,
      tool_name: value.tool_name,
      title: value.title,
      status: value.status as ActionStatus,
      created_at: value.created_at,
    };
  }
  throw new Error("Invalid activity item");
}

function parseOverview(value: unknown): Overview {
  if (!isRecord(value) || typeof value.model !== "string") throw new Error("Invalid overview");
  const downloads = value.downloads;
  const disk = value.disk;
  return {
    model: value.model,
    downloads:
      isRecord(downloads) && typeof downloads.path === "string" && typeof downloads.waiting === "number"
        ? { path: downloads.path, waiting: downloads.waiting }
        : null,
    disk:
      isRecord(disk) &&
      typeof disk.path === "string" &&
      typeof disk.free_bytes === "number" &&
      typeof disk.total_bytes === "number"
        ? { path: disk.path, free_bytes: disk.free_bytes, total_bytes: disk.total_bytes }
        : null,
    waiting: Array.isArray(value.waiting) ? value.waiting.map(parseActivity) : [],
    recent: Array.isArray(value.recent) ? value.recent.map(parseActivity) : [],
  };
}

export const getOverview = () => request("/overview", parseOverview);

// ---------- Photos ----------

const number = (v: unknown) => (typeof v === "number" ? v : 0);

function parseFaceStatus(value: unknown): FaceStatus {
  const f = isRecord(value) ? value : {};
  return {
    opencv: f.opencv === true,
    models_ready: f.models_ready === true,
    downloading: f.downloading === true,
    downloaded_bytes: number(f.downloaded_bytes),
    download_bytes: number(f.download_bytes),
    download_error: optionalString(f.download_error),
    faces_found: number(f.faces_found),
    photos_scanned: number(f.photos_scanned),
    photos_total: number(f.photos_total),
  };
}

function parsePerson(value: unknown): Person {
  if (isRecord(value) && typeof value.id === "number" && typeof value.name === "string") {
    return {
      id: value.id,
      name: value.name,
      is_me: value.is_me === true,
      photo_count: number(value.photo_count),
      cover_face_id: typeof value.cover_face_id === "number" ? value.cover_face_id : null,
    };
  }
  throw new Error("Invalid person");
}

function parsePhotoStatus(value: unknown): PhotoStatus {
  if (!isRecord(value) || typeof value.photos !== "number" || !Array.isArray(value.folders)) {
    throw new Error("Invalid photo status");
  }
  return {
    indexing: value.indexing === true,
    phase: value.phase === "faces" ? "faces" : "files",
    current_folder: optionalString(value.current_folder),
    scanned: number(value.scanned),
    total: number(value.total),
    error: optionalString(value.error),
    photos: value.photos,
    with_location: number(value.with_location),
    with_camera_date: number(value.with_camera_date),
    folders: value.folders.filter(isRecord).map(
      (f): PhotoFolder => ({
        id: number(f.id),
        path: String(f.path ?? ""),
        photo_count: number(f.photo_count),
        needs_index: f.needs_index === true,
      }),
    ),
    suggested: Array.isArray(value.suggested) ? value.suggested.filter((s): s is string => typeof s === "string") : [],
    years: Array.isArray(value.years)
      ? value.years.filter(isRecord).map((y) => ({ year: number(y.year), count: number(y.count) }))
      : [],
    place_names: value.place_names === true,
    heic: value.heic === true,
    faces: parseFaceStatus(value.faces),
    people: Array.isArray(value.people) ? value.people.map(parsePerson) : [],
  };
}

function parsePhotoSearch(value: unknown): PhotoSearch {
  if (isRecord(value) && typeof value.total === "number" && Array.isArray(value.photos)) {
    return { total: value.total, photos: value.photos.map(parsePhoto) };
  }
  throw new Error("Invalid photo search");
}

function parsePlaces(value: unknown): PhotoPlace[] {
  if (!Array.isArray(value)) throw new Error("Invalid places");
  return value
    .filter(isRecord)
    .filter((p) => typeof p.place === "string" && typeof p.count === "number")
    .map((p) => ({
      place: p.place as string,
      region: optionalString(p.region),
      country: optionalString(p.country),
      count: p.count as number,
    }));
}

export const getPhotoStatus = () => request("/photos/status", parsePhotoStatus);

export const addPhotoFolder = (path: string) =>
  request("/photos/folders", parsePhotoStatus, { method: "POST", body: { path } });

export const removePhotoFolder = (folderId: number) =>
  request(`/photos/folders/${folderId}`, parsePhotoStatus, { method: "DELETE" });

export const reindexPhotos = () => request("/photos/reindex", parsePhotoStatus, { method: "POST" });

export function searchPhotos(filters: {
  place?: string;
  year?: number | null;
  person?: string | null;
  limit?: number;
  offset?: number;
}) {
  const params = new URLSearchParams();
  if (filters.place?.trim()) params.set("place", filters.place.trim());
  if (filters.year) params.set("year", String(filters.year));
  if (filters.person) params.set("person", filters.person);
  params.set("limit", String(filters.limit ?? 60));
  params.set("offset", String(filters.offset ?? 0));
  return request(`/photos/search?${params}`, parsePhotoSearch);
}

export const getPhotoPlaces = () => request("/photos/places", parsePlaces);

/** Opens File Explorer with the photo selected. */
export const revealPhoto = (photoId: number) =>
  request(`/photos/${photoId}/reveal`, () => undefined, { method: "POST" });

export const photoUrl = (photoId: number, kind: "thumbnail" | "preview") =>
  `${API_BASE_URL}/photos/${photoId}/${kind}`;

// ---------- Faces and people ----------

/** Downloads the face models once (if needed), then looks for faces in the indexed photos. */
export const setupFaces = () => request("/photos/faces/setup", parsePhotoStatus, { method: "POST" });

/** Faces not matched to anyone yet, biggest first. */
export const listFaces = (offset = 0, limit = 60) =>
  request(`/photos/faces?limit=${limit}&offset=${offset}`, (value): { total: number; faces: FaceItem[] } => {
    if (!isRecord(value) || typeof value.total !== "number" || !Array.isArray(value.faces)) {
      throw new Error("Invalid faces");
    }
    return {
      total: value.total,
      faces: value.faces.filter(isRecord).map((f) => ({ id: number(f.id), photo_id: number(f.photo_id) })),
    };
  });

export const createPerson = (name: string, faceIds: number[], isMe: boolean) =>
  request("/photos/people", parsePhotoStatus, { method: "POST", body: { name, face_ids: faceIds, is_me: isMe } });

export const addPersonFaces = (personId: number, faceIds: number[]) =>
  request(`/photos/people/${personId}/faces`, parsePhotoStatus, { method: "POST", body: { face_ids: faceIds } });

/** "Not them": this photo is not of that person. */
export const rejectPersonPhoto = (personId: number, photoId: number) =>
  request(`/photos/people/${personId}/reject`, parsePhotoStatus, { method: "POST", body: { photo_id: photoId } });

export const deletePerson = (personId: number) =>
  request(`/photos/people/${personId}`, parsePhotoStatus, { method: "DELETE" });

export const faceUrl = (faceId: number) => `${API_BASE_URL}/photos/faces/${faceId}/crop`;

// ---------- Workshop ----------

const WORKSHOP_STATUSES: readonly WorkshopStatus[] = [
  "running", "checking", "ready", "failed", "stopped", "deployed", "rolled_back", "discarded",
];

function parseWorkshopSummary(value: unknown): WorkshopTaskSummary {
  if (isRecord(value) && typeof value.id === "number" && typeof value.title === "string" && typeof value.created_at === "string") {
    return {
      id: value.id,
      title: value.title,
      status: WORKSHOP_STATUSES.includes(value.status as WorkshopStatus) ? (value.status as WorkshopStatus) : "failed",
      model: optionalString(value.model),
      created_at: value.created_at,
      finished_at: optionalString(value.finished_at),
    };
  }
  throw new Error("Invalid workshop task");
}

function parseCheck(value: unknown) {
  return isRecord(value) ? { ok: value.ok === true, output: typeof value.output === "string" ? value.output : "" } : { ok: false, output: "" };
}

function parseWorkshopTask(value: unknown): WorkshopTask {
  const summary = parseWorkshopSummary(value);
  const v = value as Record<string, unknown>;
  return {
    ...summary,
    request: typeof v.request === "string" ? v.request : "",
    provider: optionalString(v.provider),
    branch: optionalString(v.branch),
    summary: optionalString(v.summary),
    error: optionalString(v.error),
    steps: Array.isArray(v.steps) ? v.steps.map(parseStep) : [],
    checks: isRecord(v.checks)
      ? {
          ok: v.checks.ok === true,
          typescript: parseCheck(v.checks.typescript),
          tests: parseCheck(v.checks.tests),
          conflicts: isRecord(v.checks.conflicts) ? parseCheck(v.checks.conflicts) : null,
        }
      : null,
    screenshots: Array.isArray(v.screenshots)
      ? v.screenshots.filter(isRecord).map((s) => ({ name: String(s.name ?? ""), label: String(s.label ?? "") }))
      : [],
    can_continue: v.can_continue === true,
    can_update: v.can_update === true,
  };
}

export const getWorkshop = () =>
  request("/workshop", (value): WorkshopOverview => {
    if (!isRecord(value) || !Array.isArray(value.tasks)) throw new Error("Invalid workshop");
    return {
      tasks: value.tasks.map(parseWorkshopSummary),
      running: typeof value.running === "number" ? value.running : null,
      dirty: value.dirty === true,
      browser: value.browser !== false,
    };
  });

export const startWorkshopTask = (requestText: string) =>
  request("/workshop/tasks", parseWorkshopTask, { method: "POST", body: { request: requestText } });

export const getWorkshopTask = (id: number) => request(`/workshop/tasks/${id}`, parseWorkshopTask);

export const getWorkshopDiff = (id: number) =>
  request(`/workshop/tasks/${id}/diff`, (value): WorkshopDiff => {
    if (!isRecord(value) || !Array.isArray(value.files)) throw new Error("Invalid diff");
    return {
      files: value.files.filter(isRecord).map((f) => ({ path: String(f.path ?? ""), added: number(f.added), removed: number(f.removed) })),
      patch: typeof value.patch === "string" ? value.patch : "",
    };
  });

/** Keep working on a failed or stopped task, in the same sandbox, with optional extra instructions. */
export const continueWorkshopTask = (id: number, instructions: string) =>
  request(`/workshop/tasks/${id}/continue`, parseWorkshopTask, { method: "POST", body: { instructions } });

export type WorkshopAction = "stop" | "update" | "deploy" | "rollback" | "discard";

/**
 * stop, update (combine with the latest version of the app), deploy (merge into the app),
 * rollback (revert a deploy) or discard (delete the sandbox).
 */
export const workshopAction = (id: number, action: WorkshopAction) =>
  request(`/workshop/tasks/${id}/${action}`, parseWorkshopTask, { method: "POST", timeoutMs: 120_000 });

/** version: changes when a screenshot is retaken under the same name, so the browser doesn't show an old copy. */
export const workshopShotUrl = (id: number, name: string, version?: string | null) =>
  `${API_BASE_URL}/workshop/tasks/${id}/screenshots/${name}${version ? `?v=${encodeURIComponent(version)}` : ""}`;

// ---------- Settings, models and API keys ----------

function parseSettings(value: unknown): AppSettings {
  if (!isRecord(value) || typeof value.provider !== "string" || typeof value.model !== "string") {
    throw new Error("Invalid settings");
  }
  const keys: Record<string, KeyInfo> = {};
  if (isRecord(value.keys)) {
    for (const [name, info] of Object.entries(value.keys)) {
      if (!isRecord(info)) continue;
      keys[name] = {
        set: info.set === true,
        source: info.source === "saved" || info.source === "environment" ? info.source : null,
        hint: optionalString(info.hint),
      };
    }
  }
  return {
    internet: value.internet !== false,
    provider: value.provider,
    model: value.model,
    label: typeof value.label === "string" ? value.label : value.model,
    local: value.local !== false,
    keys,
  };
}

function parseModelOption(value: unknown): ModelOption {
  if (isRecord(value) && typeof value.provider === "string" && typeof value.id === "string") {
    return {
      provider: value.provider,
      id: value.id,
      label: typeof value.label === "string" ? value.label : value.id,
      local: value.local !== false,
      detail: optionalString(value.detail),
    };
  }
  throw new Error("Invalid model");
}

export const getSettings = () => request("/settings", parseSettings);

export const updateSettings = (changes: { internet?: boolean; provider?: string; model?: string }) =>
  request("/settings", parseSettings, { method: "PUT", body: changes });

/** The key is stored by the backend in Windows Credential Manager and never sent back. */
export const saveApiKey = (name: string, key: string) =>
  request(`/settings/keys/${name}`, parseSettings, { method: "PUT", body: { key } });

export const removeApiKey = (name: string) => request(`/settings/keys/${name}`, parseSettings, { method: "DELETE" });

export const getModels = () =>
  request(
    "/models",
    (value): ModelList => {
      if (!isRecord(value) || !Array.isArray(value.options)) throw new Error("Invalid models");
      return {
        current: parseModelOption(value.current),
        options: value.options.map(parseModelOption),
        problems: Array.isArray(value.problems) ? value.problems.filter((p): p is string => typeof p === "string") : [],
      };
    },
    { timeoutMs: 30_000 },
  );

export const listConversations = () => request("/conversations", parseList(parseConversation));

export const createConversation = (name: string) =>
  request("/conversations", parseConversation, { method: "POST", body: { name } });

export const listMessages = (conversationId: number) =>
  request(`/conversations/${conversationId}/messages`, parseList(parseMessage));

function anySignal(...signals: AbortSignal[]): AbortSignal {
  const controller = new AbortController();
  for (const signal of signals) {
    if (signal.aborted) {
      controller.abort(signal.reason);
      break;
    }
    signal.addEventListener("abort", () => controller.abort(signal.reason), { once: true });
  }
  return controller.signal;
}

/** Handles one NDJSON line. Returns the saved message when the stream is finished. */
function handleStreamLine(line: string, onEvent: (event: StreamEvent) => void): Message | null {
  let event: unknown;
  try {
    event = JSON.parse(line);
  } catch {
    throw new ApiError("invalid", "The backend sent a reply that is not valid JSON.");
  }
  if (!isRecord(event)) throw new ApiError("invalid", "The backend sent an unexpected reply.");

  try {
    switch (event.type) {
      case "done":
        return parseMessage(event.message);
      case "error":
        throw new ApiError(
          "http",
          typeof event.detail === "string" ? event.detail : "The backend could not finish the reply.",
          typeof event.status === "number" ? event.status : 500,
        );
      case "delta":
      case "thinking":
        if (typeof event.text === "string") onEvent({ type: event.type, text: event.text });
        return null;
      case "step_start":
        if (typeof event.tool_name === "string" && isRecord(event.arguments)) {
          onEvent({ type: "step_start", tool_name: event.tool_name, arguments: event.arguments });
        }
        return null;
      case "step":
        onEvent({ type: "step", step: parseStep(event.step) });
        return null;
      default:
        return null; // Unknown events from a newer backend are skipped.
    }
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError("invalid", "The backend sent an unexpected reply.");
  }
}

/**
 * Sends a message and streams the reply. `onEvent` receives text and tool steps
 * as they happen; the promise resolves with the saved assistant message.
 * Aborting `stop` ends the request and nothing is saved.
 */
export async function streamMessage(
  conversationId: number,
  content: string,
  onEvent: (event: StreamEvent) => void,
  stop: AbortSignal,
): Promise<Message> {
  if (!API_BASE_URL) {
    throw new ApiError("network", "NEXT_PUBLIC_API_BASE_URL is not configured.");
  }

  const timeout = AbortSignal.timeout(STREAM_TIMEOUT_MS);
  const failure = (error: unknown) => {
    if (error instanceof ApiError) return error;
    if (stop.aborted) return new ApiError("stopped", "Stopped.");
    if (timeout.aborted) return new ApiError("timeout", "The request timed out.");
    return new ApiError("network", "Could not reach the backend.");
  };

  let res: Response;
  try {
    res = await fetch(`${API_BASE_URL}/conversations/${conversationId}/messages/stream`, {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
      signal: anySignal(stop, timeout),
    });
  } catch (error) {
    throw failure(error);
  }

  if (!res.ok) {
    throw new ApiError("http", await readDetail(res), res.status);
  }
  if (!res.body) {
    throw new ApiError("invalid", "The backend sent an empty reply.");
  }

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      let newline = buffer.indexOf("\n");
      while (newline >= 0) {
        const line = buffer.slice(0, newline).trim();
        buffer = buffer.slice(newline + 1);
        if (line) {
          const message = handleStreamLine(line, onEvent);
          if (message) return message;
        }
        newline = buffer.indexOf("\n");
      }
    }
  } catch (error) {
    throw failure(error);
  } finally {
    reader.cancel().catch(() => {});
  }
  throw new ApiError("invalid", "The reply ended before it was finished. Nothing was saved.");
}

/** Runs (approve) or drops (cancel) a proposed action. Returns the updated action and the new reply. */
export const decideAction = (actionId: number, decision: ActionDecision) =>
  request(`/actions/${actionId}/${decision}`, parseOutcome, {
    method: "POST",
    timeoutMs: ACTION_TIMEOUT_MS,
  });

/** True when the backend was reached but could not get a reply from Ollama. */
export function isOllamaFailure(error: unknown): boolean {
  return error instanceof ApiError && error.kind === "http" && (error.status === 502 || error.status === 503);
}

export function describeError(error: unknown): string {
  if (!(error instanceof ApiError)) return "Something went wrong. Try again.";
  switch (error.kind) {
    case "network":
      return API_BASE_URL
        ? `Cannot reach the backend at ${API_BASE_URL}. Check that it is running.`
        : error.message;
    case "timeout":
      return "The request took too long and was stopped. Try again.";
    case "stopped":
      return "Stopped. Nothing was saved; you can send it again.";
    case "invalid":
      return error.message;
    case "http":
      if (error.status === 404) return error.message === "Action not found" ? "That action no longer exists." : "Conversation not found.";
      // 502 details name the real problem, e.g. "The model … is not installed in Ollama. Run: ollama pull …"
      if (error.status === 502) return error.message || "The backend could not reach Ollama. Check that Ollama is running.";
      if (error.status === 409) return error.message;
      if (error.status === 503) return "Ollama took too long to respond.";
      if (error.status === 422) return "The backend rejected the request.";
      return `${error.message} (HTTP ${error.status})`;
  }
}
