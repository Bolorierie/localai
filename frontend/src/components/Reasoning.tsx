import { Brain, ChevronRight, LoaderCircle } from "lucide-react";
import { Linkify } from "./Linkify";

interface Props {
  text: string;
  /** False while the model is still reasoning. */
  done: boolean;
}

/** The model's reasoning, folded away by default: one small line you can click to read it. */
export function Reasoning({ text, done }: Props) {
  return (
    <details className="group mb-2 text-sm text-mute">
      <summary className="inline-flex cursor-pointer select-none list-none items-center gap-1.5 rounded px-1 py-0.5 hover:text-ink [&::-webkit-details-marker]:hidden">
        <ChevronRight size={13} className="transition-transform group-open:rotate-90" aria-hidden="true" />
        {done ? (
          <Brain size={13} aria-hidden="true" />
        ) : (
          <LoaderCircle size={13} className="animate-spin" aria-hidden="true" />
        )}
        {done ? "Show reasoning" : "Thinking…"}
      </summary>
      {text && (
        <p className="mt-2 max-h-72 overflow-y-auto whitespace-pre-wrap border-l border-line pl-3 text-[0.8125rem] leading-relaxed">
          <Linkify text={text} />
        </p>
      )}
    </details>
  );
}
