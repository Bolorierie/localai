import { Check, ChevronRight, LoaderCircle, X } from "lucide-react";
import type { StepView } from "@/lib/types";
import { Linkify } from "./Linkify";

const LABELS: Record<string, string> = {
  read_file: "Read file",
  write_file: "Write file",
  edit_file: "Edit file",
  run_command: "Run command",
  organize_downloads: "Organize Downloads",
  undo_organize: "Undo organizing",
  get_downloads_status: "Check Downloads",
  sort_photos: "Sort photos",
  find_large_files: "Find large files",
  find_duplicate_files: "Find duplicate files",
  search_photos: "Search photos",
  web_search: "Search the web",
  read_webpage: "Read web page",
  ws_list_files: "List files",
  ws_read_file: "Read",
  ws_search: "Search the code",
  ws_edit_file: "Edit",
  ws_write_file: "Write",
  ws_check: "Run checks",
  ws_screenshot: "Screenshot",
  ws_nudge: "Told to keep going",
  ws_update: "Combined with the latest app",
  ws_plan: "Plan",
  ws_replace_lines: "Edit lines",
  ws_review: "Checked its own change",
};

/** What a step worked on: a file or folder, or for photo search the place and dates. */
function stepTarget(args: Record<string, unknown>): string | null {
  if (typeof args.path === "string" && typeof args.start_line === "number" && typeof args.end_line === "number") {
    return `${args.path}:${args.start_line}-${args.end_line}`;
  }
  if (typeof args.view === "string" && args.width === "phone") return `${args.view} · phone`;
  const value = args.path ?? args.directory ?? args.source_dir ?? args.url ?? args.dir ?? args.view;
  if (typeof value === "string" && value.trim()) return value;
  if (typeof args.query === "string" && args.query.trim()) return `“${args.query}”`;
  if (args.automatic === true) return "automatic, before finishing";
  if (Array.isArray(args.clashes) && args.clashes.length > 0) return `clashes in ${args.clashes.join(", ")}`;
  const filters = [
    args.person,
    args.place,
    args.year,
    args.date_from && `from ${args.date_from}`,
    args.date_to && `to ${args.date_to}`,
  ]
    .filter((part) => typeof part === "string" || typeof part === "number")
    .join(" · ");
  return filters || null;
}

function StepIcon({ status }: { status: StepView["status"] }) {
  if (status === "running") return <LoaderCircle size={14} className="shrink-0 animate-spin" aria-label="Running" />;
  if (status === "ok") return <Check size={14} className="shrink-0 text-ok" aria-label="Done" />;
  return <X size={14} className="shrink-0 text-danger" aria-label="Failed" />;
}

function StepRow({ step }: { step: StepView }) {
  // A plan's screen is only for its screenshots; the plan itself is in the output.
  const target = step.tool_name === "ws_plan" ? null : stepTarget(step.arguments);
  const line = (
    <span className="flex min-w-0 items-center gap-2">
      <StepIcon status={step.status} />
      <span className="shrink-0 text-ink/90">{LABELS[step.tool_name] ?? step.tool_name}</span>
      {target && <span className="min-w-0 truncate font-mono text-xs">{target}</span>}
    </span>
  );

  if (!step.output) {
    return <li className="py-0.5 pl-5 text-sm text-mute">{line}</li>;
  }

  return (
    <li className="text-sm text-mute">
      <details className="group">
        <summary className="flex cursor-pointer list-none items-center gap-1 rounded py-0.5 hover:text-ink [&::-webkit-details-marker]:hidden">
          <ChevronRight size={14} className="shrink-0 transition-transform group-open:rotate-90" aria-hidden="true" />
          {line}
        </summary>
        <pre className="mt-1 mb-2 ml-5 max-h-60 overflow-auto whitespace-pre-wrap break-words rounded-md border border-line bg-panel p-2 font-mono text-xs leading-relaxed">
          <Linkify text={step.output} />
        </pre>
      </details>
    </li>
  );
}

/** The read-only tools the assistant used on its way to an answer. Click a step to see its output. */
export function StepList({ steps }: { steps: StepView[] }) {
  if (steps.length === 0) return null;
  return (
    <ul aria-label="Steps taken" className="mb-3 flex flex-col">
      {steps.map((step, index) => (
        <StepRow key={index} step={step} />
      ))}
    </ul>
  );
}
