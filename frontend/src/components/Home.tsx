"use client";

import {
  ArrowRight,
  Ban,
  Check,
  Cloud,
  Copy,
  FilePen,
  FileText,
  FolderOpen,
  Globe,
  HardDrive,
  Images,
  LoaderCircle,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  Undo2,
  Wrench,
  X,
  type LucideIcon,
} from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { getOverview } from "@/lib/api";
import { formatGigabytes, formatListTime, formatLongDate, greetingFor } from "@/lib/format";
import type { ActionStatus, ActivityItem, Connection, Overview } from "@/lib/types";

type Tone = "accent" | "ok" | "warn" | "violet" | "teal";

const TONES: Record<Tone, string> = {
  accent: "bg-accent/15 text-accent ring-accent/25",
  ok: "bg-ok/15 text-ok ring-ok/25",
  warn: "bg-warn/15 text-warn ring-warn/25",
  violet: "bg-violet/15 text-violet ring-violet/25",
  teal: "bg-teal/15 text-teal ring-teal/25",
};

interface QuickAction {
  icon: LucideIcon;
  tone: Tone;
  title: string;
  description: string;
  /** Sent straight away. */
  ask?: string;
  /** Put in the message box for the user to finish. */
  draft?: string;
}

const QUICK_ACTIONS: QuickAction[] = [
  {
    icon: FolderOpen,
    tone: "accent",
    title: "Tidy up Downloads",
    description: "See how your Downloads would be sorted into folders.",
    ask: "Preview how you would organize my Downloads folder.",
  },
  {
    icon: HardDrive,
    tone: "teal",
    title: "Find space hogs",
    description: "List the biggest files taking up room.",
    ask: "Find files larger than 200 MB in my Downloads folder and tell me what they are.",
  },
  {
    icon: Copy,
    tone: "violet",
    title: "Find duplicates",
    description: "Spot identical files you could delete.",
    ask: "Find duplicate files in my Downloads folder.",
  },
  {
    icon: Images,
    tone: "ok",
    title: "Find photos",
    description: "By place and year, like Shanghai in 2024.",
    draft: "Show me my photos from ",
  },
  {
    icon: FileText,
    tone: "warn",
    title: "Summarize a file",
    description: "Paste a file path and get the key points.",
    draft: "Read and summarize this file: ",
  },
  {
    icon: Globe,
    tone: "teal",
    title: "Look it up online",
    description: "News, prices, rates or how-tos, with sources.",
    draft: "Search the web: ",
  },
];

const TOOL_ICONS: Record<string, LucideIcon> = {
  write_file: FilePen,
  edit_file: FilePen,
  run_command: Terminal,
  organize_downloads: FolderOpen,
  undo_organize: Undo2,
  sort_photos: Images,
};

const STATUS_BADGES: Record<ActionStatus, { label: string; className: string; icon: LucideIcon }> = {
  pending: { label: "Waiting", className: "bg-warn/15 text-warn", icon: ShieldAlert },
  running: { label: "Running", className: "bg-raised text-mute", icon: LoaderCircle },
  done: { label: "Done", className: "bg-ok/15 text-ok", icon: Check },
  failed: { label: "Failed", className: "bg-danger/15 text-danger", icon: X },
  cancelled: { label: "Cancelled", className: "bg-raised text-mute", icon: Ban },
};

const CONNECTION_LABELS: Record<Connection, { label: string; dot: string }> = {
  checking: { label: "Checking connection…", dot: "bg-mute" },
  online: { label: "Ready", dot: "bg-ok" },
  offline: { label: "Backend offline", dot: "bg-danger" },
  "ollama-issue": { label: "Ollama not reachable", dot: "bg-warn" },
};

interface Props {
  model: string;
  local: boolean;
  connection: Connection;
  onAsk: (text: string) => void;
  onDraft: (text: string) => void;
  onOpenConversation: (id: number) => void;
  onOpenPhotos: () => void;
}

/** The start screen: a greeting, this PC at a glance, quick actions and recent approvals. */
export function Home({ model, local, connection, onAsk, onDraft, onOpenConversation, onOpenPhotos }: Props) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");

  const load = useCallback(async () => {
    setStatus("loading");
    try {
      setOverview(await getOverview());
      setStatus("ready");
    } catch {
      setStatus("error");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const now = new Date();
  const conn = CONNECTION_LABELS[connection];

  function startDraft(text: string) {
    onDraft(text);
    requestAnimationFrame(() => {
      const input = document.getElementById("chat-input");
      if (input instanceof HTMLTextAreaElement) {
        input.focus();
        input.setSelectionRange(input.value.length, input.value.length);
      }
    });
  }

  return (
    <div data-pond className="min-h-0 flex-1 overflow-y-auto">
      <div data-pond className="mx-auto flex max-w-4xl flex-col gap-8 px-4 py-6 md:py-10">
        <section className="relative overflow-hidden rounded-2xl border border-line bg-panel px-6 py-7 md:px-8 md:py-9">
          <div aria-hidden="true" className="pointer-events-none absolute -right-24 -top-28 size-80 rounded-full bg-accent/20 blur-3xl" />
          <div aria-hidden="true" className="pointer-events-none absolute -bottom-32 left-6 size-72 rounded-full bg-violet/15 blur-3xl" />
          <div className="relative">
            <p className="text-sm text-mute" suppressHydrationWarning>
              {formatLongDate(now)}
            </p>
            <h2 className="mt-1 text-3xl font-semibold tracking-tight md:text-4xl" suppressHydrationWarning>
              {greetingFor(now)}
            </h2>
            <p className="mt-3 max-w-xl text-[0.9375rem] leading-relaxed text-mute">
              {local ? (
                <>
                  I run entirely on this PC with <span className="text-ink">{model}</span>, so nothing you type leaves
                  your computer.
                </>
              ) : (
                <>
                  You&apos;re using <span className="text-ink">{model}</span> from Google, so your messages and what I
                  read for you are sent to Google. Pick a model &ldquo;On this PC&rdquo; at the top to stay local.
                </>
              )}{" "}
              Ask anything below in English or Mongolian, or start with a quick action.
            </p>
            <div className="mt-5 flex flex-wrap gap-2 text-xs">
              <span className="flex items-center gap-1.5 rounded-full border border-line bg-bg/60 px-2.5 py-1">
                <span className={`size-1.5 rounded-full ${conn.dot}`} aria-hidden="true" />
                {conn.label}
              </span>
              {!local && (
                <span className="flex items-center gap-1.5 rounded-full border border-warn/40 bg-warn/10 px-2.5 py-1 text-warn">
                  <Cloud size={13} aria-hidden="true" />
                  Cloud model
                </span>
              )}
              <span className="flex items-center gap-1.5 rounded-full border border-line bg-bg/60 px-2.5 py-1 text-mute">
                <ShieldCheck size={13} className="text-ok" aria-hidden="true" />
                Changes to your PC need your approval
              </span>
            </div>
          </div>
        </section>

        <section aria-labelledby="glance-heading">
          <div className="flex items-center justify-between">
            <h3 id="glance-heading" className="text-xs font-medium uppercase tracking-wider text-mute">
              This PC at a glance
            </h3>
            <button
              type="button"
              onClick={() => void load()}
              aria-label="Refresh"
              className="rounded p-1 text-mute hover:bg-raised hover:text-ink"
            >
              <RefreshCw size={14} className={status === "loading" ? "animate-spin" : ""} aria-hidden="true" />
            </button>
          </div>
          {status === "error" ? (
            <p role="alert" className="mt-3 rounded-xl border border-line bg-panel p-4 text-sm text-mute">
              Couldn&apos;t load this summary. Check that the backend is running, then refresh.
            </p>
          ) : (
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
              <DownloadsCard overview={overview} />
              <DiskCard overview={overview} />
              <WaitingCard overview={overview} onOpen={onOpenConversation} />
            </div>
          )}
        </section>

        <section aria-labelledby="actions-heading">
          <div className="flex items-center justify-between">
            <h3 id="actions-heading" className="text-xs font-medium uppercase tracking-wider text-mute">
              Quick actions
            </h3>
            <button
              type="button"
              onClick={onOpenPhotos}
              className="flex items-center gap-1 text-xs text-mute hover:text-ink"
            >
              <Images size={13} className="text-ok" aria-hidden="true" />
              Browse photos
              <ArrowRight size={12} aria-hidden="true" />
            </button>
          </div>
          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {QUICK_ACTIONS.map((action) => (
              <button
                key={action.title}
                type="button"
                onClick={() => (action.ask ? onAsk(action.ask) : startDraft(action.draft ?? ""))}
                className="group flex items-start gap-3 rounded-xl border border-line bg-panel p-4 text-left transition hover:-translate-y-0.5 hover:border-accent/40 hover:bg-raised"
              >
                <span className={`flex size-9 shrink-0 items-center justify-center rounded-lg ring-1 ${TONES[action.tone]}`}>
                  <action.icon size={18} aria-hidden="true" />
                </span>
                <span className="min-w-0">
                  <span className="flex items-center gap-1 font-medium">
                    {action.title}
                    <ArrowRight
                      size={14}
                      className="-translate-x-1 text-mute opacity-0 transition group-hover:translate-x-0 group-hover:opacity-100"
                      aria-hidden="true"
                    />
                  </span>
                  <span className="mt-0.5 block text-sm leading-snug text-mute">{action.description}</span>
                </span>
              </button>
            ))}
          </div>
        </section>

        <section aria-labelledby="activity-heading" className="pb-2">
          <h3 id="activity-heading" className="text-xs font-medium uppercase tracking-wider text-mute">
            Recent activity
          </h3>
          <RecentActivity overview={overview} status={status} onOpen={onOpenConversation} />
        </section>
      </div>
    </div>
  );
}

function StatCard({
  icon: Icon,
  tone,
  label,
  value,
  hint,
  children,
}: {
  icon: LucideIcon;
  tone: Tone;
  label: string;
  value: string;
  hint: string;
  children?: ReactNode;
}) {
  return (
    <div className="flex h-full flex-col rounded-xl border border-line bg-panel p-4">
      <div className="flex items-center justify-between">
        <span className="text-sm text-mute">{label}</span>
        <span className={`flex size-8 items-center justify-center rounded-lg ring-1 ${TONES[tone]}`}>
          <Icon size={16} aria-hidden="true" />
        </span>
      </div>
      <p className="mt-3 text-2xl font-semibold tabular-nums">{value}</p>
      <p className="mt-1 text-xs text-mute">{hint}</p>
      {children}
    </div>
  );
}

function DownloadsCard({ overview }: { overview: Overview | null }) {
  const downloads = overview?.downloads;
  return (
    <StatCard
      icon={FolderOpen}
      tone="accent"
      label="Downloads"
      value={overview ? (downloads ? String(downloads.waiting) : "—") : "…"}
      hint={downloads ? (downloads.waiting === 1 ? "file not sorted yet" : "files not sorted yet") : "Folder not found"}
    />
  );
}

function DiskCard({ overview }: { overview: Overview | null }) {
  const disk = overview?.disk;
  const used = disk ? 1 - disk.free_bytes / disk.total_bytes : 0;
  return (
    <StatCard
      icon={HardDrive}
      tone={used > 0.9 ? "warn" : "teal"}
      label={disk ? `Disk ${disk.path.replace(/\\$/, "")}` : "Disk"}
      value={disk ? `${formatGigabytes(disk.free_bytes)} GB free` : overview ? "—" : "…"}
      hint={disk ? `of ${formatGigabytes(disk.total_bytes)} GB` : "Not available"}
    >
      {disk && (
        <div
          className="mt-3 h-1.5 overflow-hidden rounded-full bg-raised"
          role="meter"
          aria-label="Disk used"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={Math.round(used * 100)}
        >
          <div className={`h-full rounded-full ${used > 0.9 ? "bg-warn" : "bg-teal"}`} style={{ width: `${used * 100}%` }} />
        </div>
      )}
    </StatCard>
  );
}

function WaitingCard({ overview, onOpen }: { overview: Overview | null; onOpen: (id: number) => void }) {
  const waiting = overview?.waiting ?? [];
  const card = (
    <StatCard
      icon={ShieldAlert}
      tone="warn"
      label="Waiting for you"
      value={overview ? String(waiting.length) : "…"}
      hint={waiting.length > 0 ? "Open to approve or cancel" : "Nothing to approve"}
    />
  );
  if (waiting.length === 0) return card;
  return (
    <button
      type="button"
      onClick={() => onOpen(waiting[0].conversation_id)}
      className="rounded-xl text-left transition hover:-translate-y-0.5 [&>div]:hover:border-warn/50"
    >
      {card}
    </button>
  );
}

function RecentActivity({
  overview,
  status,
  onOpen,
}: {
  overview: Overview | null;
  status: "loading" | "ready" | "error";
  onOpen: (id: number) => void;
}) {
  if (!overview) {
    return (
      <p className="mt-3 rounded-xl border border-line bg-panel p-4 text-sm text-mute">
        {status === "error" ? "Not available right now." : "Loading…"}
      </p>
    );
  }
  if (overview.recent.length === 0) {
    return (
      <p className="mt-3 rounded-xl border border-dashed border-line p-4 text-sm text-mute">
        Nothing yet. When I need to change something on your PC, it shows up here for you to approve.
      </p>
    );
  }
  return (
    <ul className="mt-3 divide-y divide-line overflow-hidden rounded-xl border border-line bg-panel">
      {overview.recent.map((item) => (
        <ActivityRow key={item.id} item={item} onOpen={onOpen} />
      ))}
    </ul>
  );
}

function ActivityRow({ item, onOpen }: { item: ActivityItem; onOpen: (id: number) => void }) {
  const Icon = TOOL_ICONS[item.tool_name] ?? Wrench;
  const badge = STATUS_BADGES[item.status];
  return (
    <li>
      <button
        type="button"
        onClick={() => onOpen(item.conversation_id)}
        className="flex w-full items-center gap-3 px-4 py-3 text-left text-sm hover:bg-raised"
      >
        <Icon size={16} className="shrink-0 text-mute" aria-hidden="true" />
        <span className="min-w-0 flex-1 truncate">{item.title}</span>
        <span className={`flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-xs ${badge.className}`}>
          <badge.icon size={12} aria-hidden="true" />
          {badge.label}
        </span>
        <span className="hidden w-16 shrink-0 text-right text-xs text-mute sm:block">{formatListTime(item.created_at)}</span>
      </button>
    </li>
  );
}
