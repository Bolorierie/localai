"use client";

import { X } from "lucide-react";
import { useEffect, useRef } from "react";
import { API_BASE_URL } from "@/lib/api";
import type { Connection } from "@/lib/types";
import { ConnectionStatus } from "./ConnectionStatus";

interface Props {
  open: boolean;
  onClose: () => void;
  model: string;
  connection: Connection;
  onRecheck: () => void;
}

export function SettingsDialog({ open, onClose, model, connection, onRecheck }: Props) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(event) => {
        if (event.target === ref.current) onClose();
      }}
      aria-labelledby="settings-title"
      className="m-auto w-[min(92vw,26rem)] rounded-lg border border-line bg-panel p-0 text-ink backdrop:bg-black/60"
    >
      <div className="flex items-center justify-between border-b border-line px-4 py-3">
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
      <dl className="space-y-4 px-4 py-4 text-sm">
        <div>
          <dt className="text-xs text-mute">Backend URL</dt>
          <dd className="mt-1 break-all font-mono text-[0.8125rem]">{API_BASE_URL || "Not configured"}</dd>
        </div>
        <div>
          <dt className="text-xs text-mute">Model</dt>
          <dd className="mt-1">{model}</dd>
        </div>
        <div>
          <dt className="text-xs text-mute">Connection</dt>
          <dd className="mt-1 flex items-center justify-between">
            <ConnectionStatus connection={connection} />
            <button
              type="button"
              onClick={onRecheck}
              className="rounded-md border border-line px-2.5 py-1 text-xs hover:bg-raised"
            >
              Check again
            </button>
          </dd>
        </div>
      </dl>
      <p className="border-t border-line px-4 py-3 text-xs text-mute">
        The app talks only to the backend. The backend talks to Ollama. The health check confirms the backend is
        running, not that Ollama is.
      </p>
    </dialog>
  );
}
