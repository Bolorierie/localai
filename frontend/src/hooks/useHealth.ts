"use client";

import { useCallback, useEffect, useState } from "react";
import { getHealth } from "@/lib/api";
import type { Connection } from "@/lib/types";

const CHECK_INTERVAL_MS = 30_000;

export function useHealth() {
  const [backend, setBackend] = useState<"checking" | "online" | "offline">("checking");
  const [model, setModel] = useState<string | null>(null);
  const [label, setLabel] = useState<string | null>(null);
  const [local, setLocal] = useState(true);
  const [ollamaIssue, setOllamaIssue] = useState(false);

  const check = useCallback(
    () =>
      getHealth().then(
        (health) => {
          setBackend("online");
          setModel(health.model || null);
          setLabel(health.label || null);
          setLocal(health.local);
        },
        () => setBackend("offline"),
      ),
    [],
  );

  useEffect(() => {
    void check();
    const interval = window.setInterval(() => {
      if (document.visibilityState === "visible") void check();
    }, CHECK_INTERVAL_MS);
    const onFocus = () => void check();
    window.addEventListener("focus", onFocus);
    return () => {
      window.clearInterval(interval);
      window.removeEventListener("focus", onFocus);
    };
  }, [check]);

  const connection: Connection =
    backend === "online" && ollamaIssue ? "ollama-issue" : backend;

  /** model: raw id, label: display name, local: false for cloud models such as Gemini. */
  return { connection, model, label, local, recheck: check, setOllamaIssue };
}
