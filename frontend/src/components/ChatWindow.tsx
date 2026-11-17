"use client";

import { ArrowDown, CircleAlert, Cpu, LoaderCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Thread } from "@/hooks/useChat";
import type { ActionDecision, UiMessage } from "@/lib/types";
import { MessageBubble } from "./MessageBubble";
import { ReplyInProgress } from "./ReplyInProgress";

const NEAR_BOTTOM_PX = 96;

interface Props {
  thread: Thread;
  model: string;
  local: boolean;
  onRetry: (message: UiMessage) => void;
  onDecide: (message: UiMessage, decision: ActionDecision) => void;
  onReload: () => void;
}

export function ChatWindow({ thread, model, local, onRetry, onDecide, onReload }: Props) {
  const { messages, load, sending, error, live } = thread;
  const scrollRef = useRef<HTMLDivElement>(null);
  const stickRef = useRef(true);
  const [atBottom, setAtBottom] = useState(true);

  function onScroll() {
    const el = scrollRef.current;
    if (!el) return;
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < NEAR_BOTTOM_PX;
    stickRef.current = near;
    setAtBottom(near);
  }

  function jumpToLatest() {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }

  // Follow new content only if the reader is already at the bottom, or just sent a message.
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const last = messages[messages.length - 1];
    if (stickRef.current || last?.delivery === "sending") el.scrollTo({ top: el.scrollHeight });
  }, [messages, sending, error, live]);

  if (load === "loading") {
    return (
      <div role="status" className="flex flex-1 items-center justify-center gap-2 text-sm text-mute">
        <LoaderCircle size={16} className="animate-spin" aria-hidden="true" />
        Loading messages
      </div>
    );
  }

  if (load === "error") {
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 text-center">
        <p role="alert" className="max-w-md text-sm text-danger">
          {error}
        </p>
        <button
          type="button"
          onClick={onReload}
          className="rounded-md border border-line px-3 py-1.5 text-sm hover:bg-raised"
        >
          Retry
        </button>
      </div>
    );
  }

  if (messages.length === 0 && !sending) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-3 px-6 text-center">
        <span className="flex size-10 items-center justify-center rounded-lg border border-line text-accent">
          <Cpu size={20} aria-hidden="true" />
        </span>
        <p className="text-lg font-medium">How can I help?</p>
        <p className="max-w-sm text-sm text-mute">
          {local
            ? `Replies come from ${model} running on this machine.`
            : `Replies come from ${model} on Google's servers; messages are sent to Google.`}{" "}
          Write in English or Mongolian.
        </p>
        {error && (
          <p role="alert" className="max-w-md text-sm text-danger">
            {error}
          </p>
        )}
      </div>
    );
  }

  return (
    <div data-pond className="relative flex min-h-0 flex-1 flex-col">
      <div data-pond ref={scrollRef} onScroll={onScroll} className="flex-1 overflow-y-auto">
        <div data-pond className="mx-auto flex max-w-3xl flex-col gap-6 px-4 py-6">
          {messages.map((message) => (
            <MessageBubble
              key={message.key}
              message={message}
              disabled={sending}
              onRetry={onRetry}
              onDecide={onDecide}
            />
          ))}
          {sending && <ReplyInProgress live={live} />}
          {error && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-danger"
            >
              <CircleAlert size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
              <span>{error}</span>
            </div>
          )}
        </div>
      </div>
      {!atBottom && (
        <button
          type="button"
          onClick={jumpToLatest}
          aria-label="Jump to latest message"
          className="absolute bottom-4 left-1/2 flex size-8 -translate-x-1/2 items-center justify-center rounded-full border border-line bg-panel text-mute shadow-lg hover:text-ink"
        >
          <ArrowDown size={16} aria-hidden="true" />
        </button>
      )}
    </div>
  );
}
