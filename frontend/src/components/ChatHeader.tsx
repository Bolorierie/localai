import { Menu } from "lucide-react";
import type { AiSettings } from "@/hooks/useAiSettings";
import { ModelPicker } from "./ModelPicker";

interface Props {
  title: string;
  model: string;
  local: boolean;
  ai: AiSettings;
  onOpenSidebar: () => void;
}

export function ChatHeader({ title, model, local, ai, onOpenSidebar }: Props) {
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
      <ModelPicker ai={ai} fallbackLabel={model} fallbackLocal={local} />
    </header>
  );
}
