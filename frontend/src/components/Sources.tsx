import { Globe } from "lucide-react";
import type { Step } from "@/lib/types";

interface Source {
  url: string;
  site: string;
  title: string;
}

/** Web pages the assistant actually read for this answer. */
function sourcesOf(steps: Step[]): Source[] {
  const seen = new Set<string>();
  const sources: Source[] = [];
  for (const step of steps) {
    if (step.tool_name !== "read_webpage" || !step.ok) continue;
    const url = step.output.match(/^URL: (\S+)/m)?.[1] ?? (typeof step.arguments.url === "string" ? step.arguments.url : "");
    if (!url || seen.has(url)) continue;
    seen.add(url);
    let site = url;
    try {
      site = new URL(url).hostname.replace(/^www\./, "");
    } catch {
      // keep the raw text
    }
    const title = step.output.match(/^Page: (.+)$/m)?.[1]?.trim() ?? site;
    sources.push({ url, site, title });
  }
  return sources;
}

export function Sources({ steps }: { steps: Step[] }) {
  const sources = sourcesOf(steps);
  if (sources.length === 0) return null;
  return (
    <div className="mt-3 flex flex-wrap gap-2" aria-label="Sources">
      {sources.map((source) => (
        <a
          key={source.url}
          href={source.url}
          target="_blank"
          rel="noopener noreferrer"
          title={source.title}
          className="flex max-w-[16rem] items-center gap-1.5 rounded-full border border-line px-2.5 py-1 text-xs text-mute hover:border-teal/50 hover:text-ink"
        >
          <Globe size={12} className="shrink-0 text-teal" aria-hidden="true" />
          <span className="shrink-0 text-ink/90">{source.site}</span>
          <span className="truncate">{source.title}</span>
        </a>
      ))}
    </div>
  );
}
