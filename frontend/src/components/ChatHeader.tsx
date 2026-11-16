import { Menu } from "lucide-react";

interface Props {
  title: string;
  model: string;
  onOpenSidebar: () => void;
}

export function ChatHeader({ title, model, onOpenSidebar }: Props) {
  return (
    <header className="flex h-12 shrink-0 items-center gap-2 border-b border-line px-3">
      <button
        type="button"
        onClick={onOpenSidebar}
        aria-label="Open sidebar"
        className="rounded p-1.5 text-mute hover:bg-raised hover:text-ink md:hidden"
      >
        <Menu size={18} aria-hidden="true" />
      </button>
      <h1 className="min-w-0 flex-1 truncate text-sm font-medium">{title}</h1>
      <span className="shrink-0 rounded border border-line px-2 py-0.5 text-xs text-mute">{model}</span>
    </header>
  );
}
