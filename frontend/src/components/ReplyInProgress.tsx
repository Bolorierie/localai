"use client";

import { Cpu } from "lucide-react";
import { uniquePhotos } from "@/lib/photos";
import { splitThinking } from "@/lib/thinking";
import type { LiveReply } from "@/lib/types";
import { LoadingIndicator } from "./LoadingIndicator";
import { Markdown } from "./Markdown";
import { PhotoGrid } from "./PhotoGrid";
import { Reasoning } from "./Reasoning";
import { StepList } from "./StepList";

/** The assistant's reply while it is still being written: tool steps, folded reasoning, and the answer so far. */
export function ReplyInProgress({ live }: { live: LiveReply | null }) {
  if (!live || (!live.text && !live.thinking && live.steps.length === 0)) {
    return <LoadingIndicator />;
  }

  // Reasoning can arrive separately (live.thinking) or inside the text as <think>…</think>.
  const inline = splitThinking(live.text);
  const reasoning = [live.thinking.trim(), inline.thinking ?? ""].filter(Boolean).join("\n\n");
  const stillThinking = !inline.thinkingDone || (live.thinking.length > 0 && !inline.answer);
  const answer = inline.answer;
  const showReasoning = reasoning.length > 0 || !inline.thinkingDone;
  const working = !answer && !showReasoning && live.steps.every((step) => step.status !== "running");

  return (
    <div className="flex gap-3" aria-live="polite" aria-busy="true">
      <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-md border border-line text-accent">
        <Cpu size={14} aria-hidden="true" />
      </span>
      <div className="min-w-0 flex-1">
        <StepList steps={live.steps} />
        {showReasoning && <Reasoning text={reasoning} done={!stillThinking} />}
        {answer ? <Markdown>{answer}</Markdown> : working && <p className="text-sm text-mute">Thinking…</p>}
        <PhotoGrid photos={uniquePhotos(live.steps.flatMap((step) => step.photos))} compact />
      </div>
    </div>
  );
}
