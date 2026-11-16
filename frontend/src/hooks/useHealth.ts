"use client";

import { useCallback, useEffect, useState } from "react";
import { getHealth } from "@/lib/api";
import type { Connection } from "@/lib/types";

const CHECK_INTERVAL_MS = 30_000;

export function useHealth() {
  const [backend, setBackend] = useState<"checking" | "online" | "offline">("checking");
  const [model, setModel] = useState<string | null>(null);
  const [ollamaIssue, setOllamaIssue] = useState(false);

  const check = useCallback(
    () =>
      getHealth().then(
        (health) => {
          setBackend("online");
          setModel(health.model || null);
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

  return { connection, model, recheck: check, setOllamaIssue };
}
