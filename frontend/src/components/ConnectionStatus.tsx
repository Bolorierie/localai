import type { Connection } from "@/lib/types";

const STATES: Record<Connection, { label: string; dot: string }> = {
  checking: { label: "Checking backend", dot: "bg-mute" },
  online: { label: "Backend online", dot: "bg-ok" },
  offline: { label: "Backend offline", dot: "bg-danger" },
  "ollama-issue": { label: "Ollama not responding", dot: "bg-warn" },
};

export function ConnectionStatus({ connection }: { connection: Connection }) {
  const { label, dot } = STATES[connection];
  return (
    <div role="status" className="flex items-center gap-2 text-xs text-mute">
      <span className={`size-2 rounded-full ${dot}`} aria-hidden="true" />
      {label}
    </div>
  );
}
