"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  createConversation,
  decideAction,
  describeError,
  isOllamaFailure,
  listConversations,
  listMessages,
  streamMessage,
} from "@/lib/api";
import { deriveName } from "@/lib/format";
import { applyStreamEvent, emptyLive } from "@/lib/live";
import type { ActionDecision, Conversation, LiveReply, Message, UiMessage } from "@/lib/types";

/** Thread slot used for a chat that has no server-side conversation yet. */
export const NEW_CHAT = 0;

export interface Thread {
  messages: UiMessage[];
  load: "loading" | "ready" | "error";
  sending: boolean;
  error: string | null;
  /** The reply being written right now, if any. */
  live: LiveReply | null;
}

const emptyThread = (): Thread => ({ messages: [], load: "ready", sending: false, error: null, live: null });

const fromServer = (m: Message): UiMessage => ({
  key: `srv-${m.id}`,
  id: m.id,
  role: m.role,
  content: m.content,
  created_at: m.created_at,
  delivery: "sent",
  action: m.action,
  steps: m.steps,
});

interface HealthControls {
  recheck: () => Promise<void>;
  setOllamaIssue: (value: boolean) => void;
}

export function useChat(health: HealthControls) {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [listState, setListState] = useState<{ status: "loading" | "ready" | "error"; error: string | null }>({
    status: "loading",
    error: null,
  });
  const [activeId, setActiveId] = useState<number | null>(null);
  const [threads, setThreads] = useState<Record<number, Thread>>({});
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const busy = useRef(new Set<number>());
  const deciding = useRef(new Set<number>());
  // Stop controllers for replies in progress, keyed by thread slot.
  const stoppers = useRef(new Map<number, AbortController>());
  const seq = useRef(0);

  const patch = useCallback((id: number, update: (thread: Thread) => Thread) => {
    setThreads((prev) => ({ ...prev, [id]: update(prev[id] ?? emptyThread()) }));
  }, []);

  const loadConversations = useCallback(async () => {
    try {
      setConversations(await listConversations());
      setListState({ status: "ready", error: null });
    } catch (error) {
      setListState({ status: "error", error: describeError(error) });
    }
  }, []);

  useEffect(() => {
    void loadConversations();
  }, [loadConversations]);

  const retryConversations = () => {
    setListState({ status: "loading", error: null });
    void loadConversations();
  };

  const loadMessages = useCallback(
    async (id: number) => {
      try {
        const loaded = await listMessages(id);
        patch(id, (t) => ({
          ...t,
          load: "ready",
          error: null,
          messages: [...loaded.map(fromServer), ...t.messages.filter((m) => m.delivery !== "sent")],
        }));
      } catch (error) {
        patch(id, (t) => ({ ...t, load: "error", error: describeError(error) }));
      }
    },
    [patch],
  );

  const select = (id: number) => {
    setActiveId(id);
    const thread = threads[id];
    if (!thread || thread.load === "error") {
      patch(id, () => ({ ...emptyThread(), load: "loading" }));
      void loadMessages(id);
    }
  };

  const newChat = () => setActiveId(null);

  const reloadActive = () => {
    if (activeId === null) return;
    patch(activeId, () => ({ ...emptyThread(), load: "loading" }));
    void loadMessages(activeId);
  };

  const send = async (raw: string) => {
    const content = raw.trim();
    if (!content) return;

    const slot = activeId ?? NEW_CHAT;
    if (busy.current.has(slot)) return;
    busy.current.add(slot);

    // Re-sending identical text after a failure reuses the failed bubble instead of adding a second one.
    const failed = threads[slot]?.messages.find((m) => m.delivery === "failed" && m.content === content);
    const key = failed?.key ?? `local-${Date.now()}-${seq.current++}`;
    const optimistic: UiMessage = failed
      ? { ...failed, delivery: "sending" }
      : {
          key,
          id: null,
          role: "user",
          content,
          created_at: new Date().toISOString(),
          delivery: "sending",
          action: null,
          steps: [],
        };

    patch(slot, (t) => ({
      ...t,
      error: null,
      sending: true,
      live: emptyLive(),
      messages: failed ? t.messages.map((m) => (m.key === key ? optimistic : m)) : [...t.messages, optimistic],
    }));

    const stopper = new AbortController();
    stoppers.current.set(slot, stopper);

    let target = slot;
    try {
      if (slot === NEW_CHAT) {
        const conversation = await createConversation(deriveName(content));
        target = conversation.id;
        busy.current.add(target);
        setConversations((prev) => [conversation, ...prev.filter((c) => c.id !== conversation.id)]);
        setThreads((prev) => ({
          ...prev,
          [NEW_CHAT]: emptyThread(),
          [target]: { ...(prev[NEW_CHAT] ?? emptyThread()), sending: true },
        }));
        setDrafts((d) => ({ ...d, [target]: d[NEW_CHAT] ?? "", [NEW_CHAT]: "" }));
        setActiveId((current) => (current === null ? target : current));
        stoppers.current.set(target, stopper);
      }
      if (stopper.signal.aborted) throw new ApiError("stopped", "Stopped.");

      const replyTarget = target;
      const reply = await streamMessage(
        replyTarget,
        content,
        (event) => patch(replyTarget, (t) => ({ ...t, live: applyStreamEvent(t.live ?? emptyLive(), event) })),
        stopper.signal,
      );
      patch(target, (t) => ({
        ...t,
        sending: false,
        live: null,
        error: null,
        messages: [...t.messages.map((m) => (m.key === key ? { ...m, delivery: "sent" as const } : m)), fromServer(reply)],
      }));
      setDrafts((d) => (d[target]?.trim() === content ? { ...d, [target]: "" } : d));
      health.setOllamaIssue(false);
    } catch (error) {
      patch(target, (t) => ({
        ...t,
        sending: false,
        live: null,
        error: describeError(error),
        messages: t.messages.map((m) => (m.key === key ? { ...m, delivery: "failed" as const } : m)),
      }));
      if (isOllamaFailure(error)) health.setOllamaIssue(true);
      else if (error instanceof ApiError && (error.kind === "network" || error.kind === "timeout")) void health.recheck();
    } finally {
      busy.current.delete(slot);
      busy.current.delete(target);
      stoppers.current.delete(slot);
      stoppers.current.delete(target);
    }
  };

  /** Stops the reply being written in the open chat. Nothing from it is saved. */
  const stop = () => stoppers.current.get(activeId ?? NEW_CHAT)?.abort();

  /** Approve or cancel the action proposed in `message`. Nothing runs until the user approves. */
  const decide = async (message: UiMessage, decision: ActionDecision) => {
    const conversationId = activeId;
    const action = message.action;
    if (conversationId === null || !action || action.status !== "pending") return;
    if (deciding.current.has(action.id)) return;
    deciding.current.add(action.id);

    const setDeciding = (value: ActionDecision | undefined) =>
      patch(conversationId, (t) => ({
        ...t,
        messages: t.messages.map((m) => (m.key === message.key ? { ...m, deciding: value } : m)),
      }));

    setDeciding(decision);
    patch(conversationId, (t) => ({ ...t, error: null }));
    try {
      const outcome = await decideAction(action.id, decision);
      patch(conversationId, (t) => ({
        ...t,
        messages: [
          ...t.messages.map((m) => (m.key === message.key ? { ...m, deciding: undefined, action: outcome.action } : m)),
          fromServer(outcome.message),
        ],
      }));
    } catch (error) {
      setDeciding(undefined);
      patch(conversationId, (t) => ({ ...t, error: describeError(error) }));
      // Someone else (another tab, a double click) already handled it: show the real state.
      if (error instanceof ApiError && error.status === 409) void loadMessages(conversationId);
    } finally {
      deciding.current.delete(action.id);
    }
  };

  const slot = activeId ?? NEW_CHAT;

  return {
    conversations,
    listState,
    retryConversations,
    activeId,
    activeConversation: conversations.find((c) => c.id === activeId) ?? null,
    thread: threads[slot] ?? emptyThread(),
    draft: drafts[slot] ?? "",
    setDraft: (value: string) => setDrafts((d) => ({ ...d, [slot]: value })),
    select,
    newChat,
    reloadActive,
    send,
    retry: (message: UiMessage) => send(message.content),
    stop,
    decide,
  };
}
