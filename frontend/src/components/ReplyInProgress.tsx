"use client";

import { Cpu } from "lucide-react";
import { uniquePhotos } from "@/lib/photos";
import type { LiveReply } from "@/lib/types";
import { LoadingIndicator } from "./LoadingIndicator";
import { Markdown } from "./Markdown";
import { PhotoGrid } from "./PhotoGrid";
import { StepList } from "./StepList";

/** The assistant's reply while it is still being written: tool steps, reasoning, and text so far. */
export function ReplyInProgress({ live }: { live: LiveReply | null }) {
  if (!live || (!live.text && !live.thinking && live.steps.length === 0)) {
    return <LoadingIndicator />;
  }

  const working = !live.text && live.steps.every((step) => step.status !== "running");

  return (
    <div className="flex gap-3" aria-live="polite" aria-busy="true">
      <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md border border-line text-accent">
        <Cpu size={14} aria-hidden="true" />
      </span>
      <div className="min-w-0 flex-1">
        <StepList steps={live.steps} />
        {live.thinking && (
          <details className="mb-2 text-sm text-mute">
            <summary className="cursor-pointer select-none">Reasoning</summary>
            <p className="mt-2 whitespace-pre-wrap border-l border-line pl-3">{live.thinking}</p>
          </details>
        )}
        {live.text ? (
          <Markdown>{live.text}</Markdown>
        ) : (
          working && <p className="text-sm text-mute">Thinking…</p>
        )}
        <PhotoGrid photos={uniquePhotos(live.steps.flatMap((step) => step.photos))} compact />
      </div>
    </div>
  );
}
