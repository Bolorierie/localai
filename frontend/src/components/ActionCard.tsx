import { Ban, Check, LoaderCircle, ShieldAlert, X } from "lucide-react";
import type { Action, ActionDecision } from "@/lib/types";

interface Props {
  action: Action;
  deciding?: ActionDecision;
  onDecide: (decision: ActionDecision) => void;
}

/** Approve/Cancel controls under a reply that proposes a change. The change itself is described in the reply. */
export function ActionCard({ action, deciding, onDecide }: Props) {
  if (action.status === "pending") {
    return (
      <div
        role="group"
        aria-label="Approve this action"
        className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-warn/40 bg-warn/10 px-3 py-2.5"
      >
        <span className="mr-auto flex items-center gap-1.5 text-sm text-warn">
          <ShieldAlert size={15} aria-hidden="true" />
          Waiting for your approval
        </span>
        <button
          type="button"
          disabled={deciding !== undefined}
          onClick={() => onDecide("cancel")}
          className="flex items-center gap-1.5 rounded-md border border-line px-3 py-1.5 text-sm hover:bg-raised disabled:opacity-50"
        >
          {deciding === "cancel" ? (
            <LoaderCircle size={14} className="animate-spin" aria-hidden="true" />
          ) : (
            <X size={14} aria-hidden="true" />
          )}
          Cancel
        </button>
        <button
          type="button"
          disabled={deciding !== undefined}
          onClick={() => onDecide("approve")}
          className="flex items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-bg hover:opacity-90 disabled:opacity-50"
        >
          {deciding === "approve" ? (
            <LoaderCircle size={14} className="animate-spin" aria-hidden="true" />
          ) : (
            <Check size={14} aria-hidden="true" />
          )}
          {deciding === "approve" ? "Running…" : "Approve"}
        </button>
      </div>
    );
  }

  const status = {
    running: { icon: <LoaderCircle size={14} className="animate-spin" aria-hidden="true" />, text: "Running…", tone: "text-mute" },
    done: { icon: <Check size={14} aria-hidden="true" />, text: "Approved and done", tone: "text-ok" },
    failed: { icon: <X size={14} aria-hidden="true" />, text: "Approved, but it failed", tone: "text-danger" },
    cancelled: { icon: <Ban size={14} aria-hidden="true" />, text: "Cancelled", tone: "text-mute" },
  }[action.status];

  return (
    <p className={`mt-3 flex items-center gap-1.5 text-sm ${status.tone}`}>
      {status.icon}
      {status.text}
    </p>
  );
}
