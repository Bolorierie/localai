"use client";

import { Cloud, Cpu } from "lucide-react";
import type { AiSettings } from "@/hooks/useAiSettings";

const keyOf = (provider: string, id: string) => `${provider}::${id}`;

interface Props {
  ai: AiSettings;
  /** Shown before the model list has loaded. */
  fallbackLabel: string;
  fallbackLocal: boolean;
  /** Full-width version for the Settings dialog. */
  wide?: boolean;
  id?: string;
}

/** Choose which AI answers: models installed in Ollama, or Gemini when a Google key is set. */
export function ModelPicker({ ai, fallbackLabel, fallbackLocal, wide = false, id }: Props) {
  const options = ai.models?.options ?? [];
  const current = ai.models?.current;
  const local = current ? current.local : fallbackLocal;
  const Icon = local ? Cpu : Cloud;

  if (!current || options.length === 0) {
    return (
      <span
        className={`flex items-center gap-1.5 rounded border px-2 py-0.5 text-xs ${
          local ? "border-line text-mute" : "border-warn/40 text-warn"
        }`}
      >
        <Icon size={12} aria-hidden="true" />
        {fallbackLabel}
      </span>
    );
  }

  const groups = [
    { title: "On this PC", items: options.filter((o) => o.local) },
    { title: "Cloud (Google)", items: options.filter((o) => !o.local) },
  ].filter((g) => g.items.length > 0);

  return (
    <label
      className={`relative flex items-center gap-1.5 rounded border text-xs ${
        local ? "border-line text-mute hover:text-ink" : "border-warn/40 text-warn"
      } ${wide ? "w-full px-3 py-2 text-sm" : "px-2 py-0.5"}`}
      title={local ? "Runs on this PC" : "Runs on Google's servers: messages are sent to Google"}
    >
      <Icon size={wide ? 15 : 12} className="shrink-0" aria-hidden="true" />
      <span className="sr-only">AI model</span>
      <select
        id={id}
        value={keyOf(current.provider, current.id)}
        onChange={(event) => {
          const chosen = options.find((o) => keyOf(o.provider, o.id) === event.target.value);
          if (chosen) void ai.choose(chosen);
        }}
        className={`min-w-0 cursor-pointer appearance-none bg-transparent pr-4 outline-none ${wide ? "flex-1" : "max-w-[11rem]"}`}
      >
        {groups.map((group) => (
          <optgroup key={group.title} label={group.title} className="bg-panel text-ink">
            {group.items.map((option) => (
              <option key={keyOf(option.provider, option.id)} value={keyOf(option.provider, option.id)} className="bg-panel text-ink">
                {option.label}
                {option.detail ? ` · ${option.detail}` : ""}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
      <span aria-hidden="true" className="pointer-events-none absolute right-2 text-[0.6rem]">
        ▾
      </span>
    </label>
  );
}
