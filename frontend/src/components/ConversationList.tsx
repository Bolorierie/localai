import { formatListTime } from "@/lib/format";
import type { Conversation } from "@/lib/types";

interface Props {
  conversations: Conversation[];
  status: "loading" | "ready" | "error";
  error: string | null;
  activeId: number | null;
  onSelect: (id: number) => void;
  onRetry: () => void;
}

export function ConversationList({ conversations, status, error, activeId, onSelect, onRetry }: Props) {
  if (status === "loading") {
    return (
      <div className="space-y-2 px-3 py-2" aria-busy="true" aria-label="Loading conversations">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="h-9 animate-pulse rounded-md bg-raised" />
        ))}
      </div>
    );
  }

  if (status === "error") {
    return (
      <div className="px-4 py-3 text-sm">
        <p role="alert" className="text-danger">
          {error}
        </p>
        <button
          type="button"
          onClick={onRetry}
          className="mt-2 rounded-md border border-line px-2.5 py-1 text-xs hover:bg-raised"
        >
          Retry
        </button>
      </div>
    );
  }

  if (conversations.length === 0) {
    return <p className="px-4 py-3 text-sm text-mute">No conversations yet.</p>;
  }

  return (
    <ul className="space-y-0.5 px-2">
      {conversations.map((conversation) => {
        const active = conversation.id === activeId;
        return (
          <li key={conversation.id}>
            <button
              type="button"
              onClick={() => onSelect(conversation.id)}
              aria-current={active ? "page" : undefined}
              className={`flex w-full flex-col rounded-md px-2.5 py-1.5 text-left transition-colors ${
                active ? "bg-raised" : "hover:bg-raised/60"
              }`}
            >
              <span className="truncate text-sm">{conversation.name}</span>
              <span className="text-xs text-mute">{formatListTime(conversation.created_at)}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
