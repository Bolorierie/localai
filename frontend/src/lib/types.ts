export type Role = "user" | "assistant";

export interface Conversation {
  id: number;
  name: string;
  created_at: string;
}

export interface Message {
  id: number;
  conversation_id: number;
  role: Role;
  content: string;
  created_at: string;
}

export interface Health {
  status: string;
  model: string;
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
}

export type Connection = "checking" | "online" | "offline" | "ollama-issue";
