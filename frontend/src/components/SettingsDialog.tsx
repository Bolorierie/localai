"use client";

import { Cloud, Cpu, ExternalLink, Fish, Globe, KeyRound, LoaderCircle, RefreshCw, TriangleAlert, X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import type { AiSettings } from "@/hooks/useAiSettings";
import { setKoiPond, useKoiPond } from "@/hooks/useKoiPond";
import { API_BASE_URL } from "@/lib/api";
import type { Connection } from "@/lib/types";
import { ConnectionStatus } from "./ConnectionStatus";
import { ModelPicker } from "./ModelPicker";

interface Props {
  open: boolean;
  onClose: () => void;
  model: string;
  local: boolean;
  connection: Connection;
  onRecheck: () => void;
  ai: AiSettings;
}

function Section({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <section className="border-b border-line px-5 py-4 last:border-b-0">
      <h3 className="flex items-center gap-2 text-sm font-semibold">
        {icon}
        {title}
      </h3>
      <div className="mt-3 space-y-3 text-sm">{children}</div>
    </section>
  );
}

function Switch({ checked, onChange, label }: { checked: boolean; onChange: (value: boolean) => void; label: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
      className={`relative h-6 w-11 shrink-0 rounded-full p-0 transition-colors ${checked ? "bg-ok" : "bg-raised ring-1 ring-line"}`}
    >
      <span
        className={`absolute left-0 top-0.5 size-5 rounded-full bg-white shadow transition-transform ${
          checked ? "translate-x-[1.375rem]" : "translate-x-0.5"
        }`}
      />
    </button>
  );
}

function GoogleKey({ ai }: { ai: AiSettings }) {
  const info = ai.settings?.keys.google;
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!value.trim()) return;
    setBusy(true);
    if (await ai.saveKey("google", value)) setValue("");
    setBusy(false);
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <span className="font-medium">Google AI Studio (Gemini)</span>
        <span className={`text-xs ${info?.set ? "text-ok" : "text-mute"}`}>
          {info?.set
            ? info.source === "environment"
              ? `From GOOGLE_API_KEY in .env · ${info.hint}`
              : `Saved · ends in ${info.hint?.replace("…", "")}`
            : "Not set"}
        </span>
      </div>
      <form onSubmit={save} className="flex gap-2">
        <label htmlFor="google-key" className="sr-only">
          Google AI Studio API key
        </label>
        <input
          id="google-key"
          type="password"
          value={value}
          onChange={(event) => setValue(event.target.value)}
          autoComplete="off"
          spellCheck={false}
          placeholder={info?.set ? "Paste a new key to replace it" : "Paste your API key"}
          className="min-w-0 flex-1 rounded-lg border border-line bg-bg px-3 py-2 font-mono text-xs outline-none placeholder:font-sans placeholder:text-mute focus:border-accent/60"
        />
        <button
          type="submit"
          disabled={busy || !value.trim()}
          className="flex items-center gap-1.5 rounded-lg bg-accent px-3 py-2 text-xs font-medium text-bg hover:opacity-90 disabled:opacity-40"
        >
          {busy && <LoaderCircle size={13} className="animate-spin" aria-hidden="true" />}
          Save
        </button>
        {info?.source === "saved" && (
          <button
            type="button"
            onClick={() => void ai.removeKey("google")}
            className="rounded-lg border border-line px-3 py-2 text-xs hover:border-danger/50 hover:text-danger"
          >
            Remove
          </button>
        )}
      </form>
      <p className="text-xs leading-relaxed text-mute">
        Get a free key at{" "}
        <a
          href="https://aistudio.google.com/apikey"
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-0.5 text-accent underline underline-offset-2"
        >
          aistudio.google.com/apikey
          <ExternalLink size={11} aria-hidden="true" />
        </a>
        . It is stored in Windows Credential Manager on this PC, never in the project files, and is never shown again
        in full.
      </p>
    </div>
  );
}

export function SettingsDialog({ open, onClose, model, local, connection, onRecheck, ai }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const settings = ai.settings;
  const koiPond = useKoiPond();

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      void ai.refreshModels();
    }
    if (!open && dialog.open) dialog.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- refresh only when the dialog opens
  }, [open]);

  const isLocal = ai.models?.current.local ?? local;

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(event) => {
        if (event.target === ref.current) onClose();
      }}
      aria-labelledby="settings-title"
      className="m-auto max-h-[90dvh] w-[min(94vw,34rem)] overflow-y-auto rounded-xl border border-line bg-panel p-0 text-ink backdrop:bg-black/60"
    >
      <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-panel px-5 py-3">
        <h2 id="settings-title" className="text-sm font-semibold">
          Settings
        </h2>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close settings"
          className="rounded p-1 text-mute hover:bg-raised hover:text-ink"
        >
          <X size={16} aria-hidden="true" />
        </button>
      </div>

      {ai.error && (
        <p role="alert" className="mx-5 mt-4 rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-danger">
          {ai.error}
        </p>
      )}

      <Section icon={isLocal ? <Cpu size={15} className="text-accent" /> : <Cloud size={15} className="text-warn" />} title="AI model">
        <div className="flex items-center gap-2">
          <div className="min-w-0 flex-1">
            <ModelPicker ai={ai} fallbackLabel={model} fallbackLocal={local} wide id="settings-model" />
          </div>
          <button
            type="button"
            onClick={() => void ai.refreshModels()}
            aria-label="Refresh the model list"
            className="rounded-lg border border-line p-2 text-mute hover:bg-raised hover:text-ink"
          >
            <RefreshCw size={14} className={ai.loadingModels ? "animate-spin" : ""} aria-hidden="true" />
          </button>
        </div>
        {isLocal ? (
          <p className="text-xs text-mute">Runs on this PC with Ollama. Nothing you type leaves your computer.</p>
        ) : (
          <p className="flex gap-2 rounded-lg border border-warn/40 bg-warn/10 px-3 py-2 text-xs leading-relaxed text-warn">
            <TriangleAlert size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
            This model runs on Google&apos;s servers. Your messages, and anything the assistant reads for you (file
            text, web pages, photo names), are sent to Google. Pick a model under &ldquo;On this PC&rdquo; to keep
            everything local.
          </p>
        )}
        {ai.models?.problems.map((problem) => (
          <p key={problem} className="text-xs text-warn">
            {problem}
          </p>
        ))}
        {!settings?.keys.google?.set && (
          <p className="text-xs text-mute">Add a Google AI Studio key below to also choose Gemini models.</p>
        )}
      </Section>

      <Section icon={<Globe size={15} className="text-teal" />} title="Internet">
        <div className="flex items-start justify-between gap-4">
          <p className="text-xs leading-relaxed text-mute">
            Let the assistant search the web and read pages for current information. Only your search words and the
            pages it opens go online.
          </p>
          <Switch
            checked={settings?.internet ?? true}
            onChange={(value) => void ai.setInternet(value)}
            label="Allow internet"
          />
        </div>
      </Section>

      <Section icon={<Fish size={15} className="text-warn" />} title="Appearance">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="font-medium">Koi pond</p>
            <p className="mt-1 text-xs leading-relaxed text-mute">
              Koi swim slowly behind your chats. Click an empty spot to feed them.
            </p>
          </div>
          <Switch checked={koiPond} onChange={setKoiPond} label="Koi pond background" />
        </div>
      </Section>

      <Section icon={<KeyRound size={15} className="text-violet" />} title="API keys">
        <GoogleKey ai={ai} />
      </Section>

      <Section icon={<Cpu size={15} className="text-mute" />} title="Connection">
        <div className="flex items-center justify-between">
          <ConnectionStatus connection={connection} />
          <button type="button" onClick={onRecheck} className="rounded-md border border-line px-2.5 py-1 text-xs hover:bg-raised">
            Check again
          </button>
        </div>
        <p className="break-all font-mono text-xs text-mute">Backend: {API_BASE_URL || "Not configured"}</p>
      </Section>
    </dialog>
  );
}
