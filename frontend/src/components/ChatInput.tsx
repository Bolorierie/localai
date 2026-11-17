"use client";

import { ArrowUp, Square } from "lucide-react";
import { useLayoutEffect, useRef, type KeyboardEvent } from "react";

const MAX_HEIGHT_PX = 200;

interface Props {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onStop: () => void;
  sending: boolean;
  disabled: boolean;
}

export function ChatInput({ value, onChange, onSubmit, onStop, sending, disabled }: Props) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const canSend = value.trim().length > 0 && !sending && !disabled;

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, MAX_HEIGHT_PX)}px`;
  }, [value]);

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    if (canSend) onSubmit();
  }

  return (
    <div className="border-t border-line bg-bg/80 px-4 pb-4 pt-3 backdrop-blur-sm">
      <div className="mx-auto max-w-3xl">
        <div className="flex items-end gap-2 rounded-lg border border-line bg-panel p-2 focus-within:border-accent/60">
          <textarea
            ref={ref}
            id="chat-input"
            rows={1}
            value={value}
            readOnly={sending}
            aria-label="Message"
            aria-busy={sending}
            placeholder="Message Local AI"
            onChange={(event) => onChange(event.target.value)}
            onKeyDown={onKeyDown}
            className="max-h-[200px] min-h-9 flex-1 resize-none bg-transparent px-2 py-1.5 text-[0.9375rem] leading-relaxed outline-none placeholder:text-mute"
          />
          {sending ? (
            <button
              type="button"
              onClick={onStop}
              aria-label="Stop generating"
              title="Stop"
              className="flex size-9 shrink-0 items-center justify-center rounded-md border border-line bg-raised text-ink transition-colors hover:border-danger/60 hover:text-danger"
            >
              <Square size={13} fill="currentColor" aria-hidden="true" />
            </button>
          ) : (
            <button
              type="button"
              onClick={onSubmit}
              disabled={!canSend}
              aria-label="Send message"
              className="flex size-9 shrink-0 items-center justify-center rounded-md bg-accent text-bg transition-opacity disabled:cursor-not-allowed disabled:opacity-30"
            >
              <ArrowUp size={16} aria-hidden="true" />
            </button>
          )}
        </div>
        <p className="mt-2 text-center text-xs text-mute">Enter to send · Shift+Enter for a new line</p>
      </div>
    </div>
  );
}
