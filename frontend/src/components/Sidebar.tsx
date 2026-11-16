import { Cpu, Plus, Settings, X } from "lucide-react";
import type { Connection, Conversation } from "@/lib/types";
import { ConnectionStatus } from "./ConnectionStatus";
import { ConversationList } from "./ConversationList";

interface Props {
  open: boolean;
  onClose: () => void;
  conversations: Conversation[];
  listStatus: "loading" | "ready" | "error";
  listError: string | null;
  activeId: number | null;
  connection: Connection;
  onSelect: (id: number) => void;
  onNewChat: () => void;
  onRetryList: () => void;
  onOpenSettings: () => void;
}

export function Sidebar(props: Props) {
  const { open, onClose, onSelect, onNewChat, onOpenSettings } = props;

  return (
    <>
      {open && <div className="fixed inset-0 z-20 bg-black/60 md:hidden" onClick={onClose} aria-hidden="true" />}
      <aside
        aria-label="Sidebar"
        className={`fixed inset-y-0 left-0 z-30 flex w-72 shrink-0 flex-col border-r border-line bg-panel transition-transform duration-150 md:static md:translate-x-0 ${
          open ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex h-12 items-center justify-between px-4">
          <div className="flex items-center gap-2 font-semibold">
            <Cpu size={18} className="text-accent" aria-hidden="true" />
            Local AI
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close sidebar"
            className="rounded p-1.5 text-mute hover:bg-raised hover:text-ink md:hidden"
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>

        <div className="px-3 pb-3">
          <button
            type="button"
            onClick={onNewChat}
            className="flex w-full items-center gap-2 rounded-md border border-line px-3 py-2 text-sm hover:bg-raised"
          >
            <Plus size={16} aria-hidden="true" />
            New chat
          </button>
        </div>

        <nav aria-label="Conversations" className="min-h-0 flex-1 overflow-y-auto pb-2">
          <ConversationList
            conversations={props.conversations}
            status={props.listStatus}
            error={props.listError}
            activeId={props.activeId}
            onSelect={onSelect}
            onRetry={props.onRetryList}
          />
        </nav>

        <div className="space-y-2 border-t border-line p-3">
          <button
            type="button"
            onClick={onOpenSettings}
            className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-sm text-mute hover:bg-raised hover:text-ink"
          >
            <Settings size={16} aria-hidden="true" />
            Settings
          </button>
          <div className="px-2.5">
            <ConnectionStatus connection={props.connection} />
          </div>
        </div>
      </aside>
    </>
  );
}
