export type Role = "user" | "assistant";

export interface Conversation {
  id: number;
  name: string;
  created_at: string;
}

export type ActionStatus = "pending" | "running" | "done" | "failed" | "cancelled";

/** A change the model proposed. It only runs after the user approves it. */
export interface Action {
  id: number;
  tool_name: string;
  summary: string;
  status: ActionStatus;
  result: string | null;
}

/** A photo from the photo index. taken_at is camera time ("YYYY-MM-DD HH:MM"), not converted to any timezone. */
export interface PhotoItem {
  id: number;
  name: string;
  taken_at: string | null;
  date_source: "camera" | "file" | null;
  place: string | null;
  region: string | null;
  country: string | null;
}

export interface PhotoFolder {
  id: number;
  path: string;
  photo_count: number;
  needs_index: boolean;
}

export interface FaceStatus {
  opencv: boolean;
  models_ready: boolean;
  downloading: boolean;
  downloaded_bytes: number;
  download_bytes: number;
  download_error: string | null;
  faces_found: number;
  photos_scanned: number;
  photos_total: number;
}

/** Someone the app can find in photos. */
export interface Person {
  id: number;
  name: string;
  is_me: boolean;
  photo_count: number;
  cover_face_id: number | null;
}

export interface FaceItem {
  id: number;
  photo_id: number;
}

export interface PhotoStatus {
  indexing: boolean;
  phase: "files" | "faces";
  current_folder: string | null;
  scanned: number;
  total: number;
  error: string | null;
  photos: number;
  with_location: number;
  with_camera_date: number;
  folders: PhotoFolder[];
  suggested: string[];
  years: { year: number; count: number }[];
  place_names: boolean;
  heic: boolean;
  faces: FaceStatus;
  people: Person[];
}

export interface PhotoPlace {
  place: string;
  region: string | null;
  country: string | null;
  count: number;
}

export interface PhotoSearch {
  total: number;
  photos: PhotoItem[];
}

/** A read-only tool the assistant ran on its own while answering. */
export interface Step {
  tool_name: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  output: string;
  photos: PhotoItem[];
}

export interface Message {
  id: number;
  conversation_id: number;
  role: Role;
  content: string;
  created_at: string;
  action: Action | null;
  steps: Step[];
}

/** Returned after approving or cancelling an action. */
export interface ActionOutcome {
  action: Action;
  message: Message;
}

export type ActionDecision = "approve" | "cancel";

/** Events streamed while a reply is being written. The final message arrives separately. */
export type StreamEvent =
  | { type: "delta"; text: string }
  | { type: "thinking"; text: string }
  | { type: "step_start"; tool_name: string; arguments: Record<string, unknown> }
  | { type: "step"; step: Step };

/** A tool step as displayed: still running, or finished. */
export interface StepView {
  tool_name: string;
  arguments: Record<string, unknown>;
  status: "running" | "ok" | "failed";
  output: string | null;
  photos: PhotoItem[];
}

/** What the assistant has done and written so far, while a reply streams in. */
export interface LiveReply {
  text: string;
  thinking: string;
  steps: StepView[];
}

/** An approval request, as listed on the home screen. */
export interface ActivityItem {
  id: number;
  conversation_id: number;
  tool_name: string;
  title: string;
  status: ActionStatus;
  created_at: string;
}

/** What the home screen shows about this PC. */
export interface Overview {
  model: string;
  downloads: { path: string; waiting: number } | null;
  disk: { path: string; free_bytes: number; total_bytes: number } | null;
  waiting: ActivityItem[];
  recent: ActivityItem[];
}

export type WorkshopStatus =
  | "running"
  | "checking"
  | "ready"
  | "failed"
  | "stopped"
  | "deployed"
  | "rolled_back"
  | "discarded";

export interface WorkshopTaskSummary {
  id: number;
  title: string;
  status: WorkshopStatus;
  model: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface WorkshopCheck {
  ok: boolean;
  output: string;
}

export interface WorkshopTask extends WorkshopTaskSummary {
  request: string;
  provider: string | null;
  branch: string | null;
  summary: string | null;
  error: string | null;
  steps: Step[];
  /** conflicts: only while combining with a newer version of the app, when clash markers are left. */
  checks: { ok: boolean; typescript: WorkshopCheck; tests: WorkshopCheck; conflicts: WorkshopCheck | null } | null;
  screenshots: { name: string; label: string }[];
  /** Failed or stopped, and its sandbox still exists. */
  can_continue: boolean;
  /** Ready, but made from an older version of the app, so Deploy may clash. */
  can_update: boolean;
}

export interface WorkshopOverview {
  tasks: WorkshopTaskSummary[];
  running: number | null;
  dirty: boolean;
  browser: boolean;
}

export interface WorkshopDiff {
  files: { path: string; added: number; removed: number }[];
  patch: string;
}

export interface Health {
  status: string;
  model: string;
  label: string;
  /** True when the model runs on this PC; false for a cloud model such as Gemini. */
  local: boolean;
}

export interface KeyInfo {
  set: boolean;
  source: "saved" | "environment" | null;
  hint: string | null;
}

export interface AppSettings {
  internet: boolean;
  provider: string;
  model: string;
  label: string;
  local: boolean;
  keys: Record<string, KeyInfo>;
}

export interface ModelOption {
  provider: string;
  id: string;
  label: string;
  local: boolean;
  detail: string | null;
}

export interface ModelList {
  current: ModelOption;
  options: ModelOption[];
  problems: string[];
}

export type Delivery = "sent" | "sending" | "failed";

/** A message as displayed in the UI. Optimistic messages have no server id yet. */
export interface UiMessage {
  key: string;
  id: number | null;
  role: Role;
  content: string;
  created_at: string;
  delivery: Delivery;
  action: Action | null;
  steps: Step[];
  /** Set while an approve or cancel request for this message's action is in flight. */
  deciding?: ActionDecision;
}

export type Connection = "checking" | "online" | "offline" | "ollama-issue";
