import type { Conversation, Health, Message } from "./types";

export const API_BASE_URL = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "").replace(/\/+$/, "");

// The backend waits up to 120 s for Ollama; allow a margin on top.
const SHORT_TIMEOUT_MS = 15_000;
const GENERATION_TIMEOUT_MS = 150_000;

export type ApiErrorKind = "network" | "timeout" | "http" | "invalid";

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
    };
  }
  throw new Error("Invalid message");
}

function parseList<T>(parseItem: (value: unknown) => T) {
  return (value: unknown): T[] => {
    if (!Array.isArray(value)) throw new Error("Expected an array");
    return value.map(parseItem);
  };
}

function parseHealth(value: unknown): Health {
  if (isRecord(value) && typeof value.status === "string") {
    return { status: value.status, model: typeof value.model === "string" ? value.model : "" };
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
  options: { method?: "GET" | "POST"; body?: unknown; timeoutMs?: number } = {},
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

export const listConversations = () => request("/conversations", parseList(parseConversation));

export const createConversation = (name: string) =>
  request("/conversations", parseConversation, { method: "POST", body: { name } });

export const listMessages = (conversationId: number) =>
  request(`/conversations/${conversationId}/messages`, parseList(parseMessage));

/** Returns ONLY the new assistant message. The backend stores the user message itself. */
export const sendMessage = (conversationId: number, content: string) =>
  request(`/conversations/${conversationId}/messages`, parseMessage, {
    method: "POST",
    body: { content },
    timeoutMs: GENERATION_TIMEOUT_MS,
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
      return "The request timed out. Ollama may still be generating; reopen the conversation later to check.";
    case "invalid":
      return error.message;
    case "http":
      if (error.status === 404) return "Conversation not found.";
      if (error.status === 502) return "The backend could not reach Ollama. Check that Ollama is running.";
      if (error.status === 503) return "Ollama took too long to respond.";
      if (error.status === 422) return "The backend rejected the request.";
      return `${error.message} (HTTP ${error.status})`;
  }
}
