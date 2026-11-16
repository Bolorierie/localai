"use client";

import { Cpu } from "lucide-react";
import { useEffect, useState } from "react";

export function LoadingIndicator() {
  const [seconds, setSeconds] = useState(0);

  useEffect(() => {
    const id = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => window.clearInterval(id);
  }, []);

  return (
    <div role="status" aria-live="polite" className="flex items-center gap-3">
      <span className="flex size-7 shrink-0 items-center justify-center rounded-md border border-line text-accent">
        <Cpu size={14} aria-hidden="true" />
      </span>
      <span className="flex items-center gap-1" aria-hidden="true">
        {[0, 1, 2].map((i) => (
          <span
            key={i}
            className="size-1.5 animate-pulse rounded-full bg-mute"
            style={{ animationDelay: `${i * 200}ms` }}
          />
        ))}
      </span>
      <span className="text-sm text-mute">
        Generating response{seconds >= 3 ? ` · ${seconds}s` : ""}
      </span>
    </div>
  );
}
