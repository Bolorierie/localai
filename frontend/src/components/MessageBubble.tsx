import { CircleAlert, Cpu, RefreshCw } from "lucide-react";
import { formatTime } from "@/lib/format";
import { stepView } from "@/lib/live";
import { uniquePhotos } from "@/lib/photos";
import { splitThinking } from "@/lib/thinking";
import type { ActionDecision, UiMessage } from "@/lib/types";
import { ActionCard } from "./ActionCard";
import { CopyButton } from "./CopyButton";
import { Linkify } from "./Linkify";
import { Markdown } from "./Markdown";
import { PhotoGrid } from "./PhotoGrid";
import { Reasoning } from "./Reasoning";
import { Sources } from "./Sources";
import { StepList } from "./StepList";

interface Props {
  message: UiMessage;
  disabled: boolean;
  onRetry: (message: UiMessage) => void;
  onDecide: (message: UiMessage, decision: ActionDecision) => void;
}

export function MessageBubble({ message, disabled, onRetry, onDecide }: Props) {
  const time = formatTime(message.created_at);

  if (message.role === "user") {
    return (
      <div className="flex flex-col items-end gap-1">
        <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-lg rounded-br-sm bg-raised px-3.5 py-2.5 text-[0.9375rem] leading-relaxed">
          <Linkify text={message.content} />
        </div>
        <div className="flex items-center gap-2 text-xs text-mute">
          {message.delivery === "sending" && <span>Sending…</span>}
          {message.delivery === "failed" && (
            <>
              <span className="flex items-center gap-1 text-danger">
                <CircleAlert size={13} aria-hidden="true" />
                No reply
              </span>
              <button
                type="button"
                disabled={disabled}
                onClick={() => onRetry(message)}
                className="flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-raised hover:text-ink disabled:opacity-50"
              >
                <RefreshCw size={12} aria-hidden="true" />
                Retry
              </button>
            </>
          )}
          {message.delivery === "sent" && time}
        </div>
      </div>
    );
  }

  const { thinking, answer } = splitThinking(message.content);
  const photos = uniquePhotos(message.steps.flatMap((step) => step.photos));

  return (
    <div className="flex gap-3">
      <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md border border-line text-accent">
        <Cpu size={14} aria-hidden="true" />
      </span>
      <div className="min-w-0 flex-1">
        <StepList steps={message.steps.map(stepView)} />
        {thinking && <Reasoning text={thinking} done />}
        <Markdown>{answer}</Markdown>
        <PhotoGrid photos={photos} compact />
        <Sources steps={message.steps} />
        {message.action && (
          <ActionCard
            action={message.action}
            deciding={message.deciding}
            onDecide={(decision) => onDecide(message, decision)}
          />
        )}
        <div className="mt-2 flex items-center gap-1 text-xs text-mute">
          <span className="mr-1">{time}</span>
          <CopyButton text={answer} label="Copy response" showLabel />
        </div>
      </div>
    </div>
  );
}
