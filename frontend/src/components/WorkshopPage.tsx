"use client";

import {
  Ban,
  Check,
  CircleAlert,
  FlaskConical,
  GitMerge,
  Hammer,
  LoaderCircle,
  Play,
  Rocket,
  ShieldCheck,
  Square,
  Trash2,
  Undo2,
  X,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  continueWorkshopTask,
  describeError,
  getWorkshop,
  getWorkshopDiff,
  getWorkshopTask,
  startWorkshopTask,
  workshopAction,
  workshopShotUrl,
  type WorkshopAction,
} from "@/lib/api";
import { formatListTime } from "@/lib/format";
import { stepView } from "@/lib/live";
import type { WorkshopDiff, WorkshopOverview, WorkshopStatus, WorkshopTask } from "@/lib/types";
import { StepList } from "./StepList";

const STATUS: Record<WorkshopStatus, { label: string; className: string }> = {
  running: { label: "Working", className: "bg-accent/15 text-accent" },
  checking: { label: "Checking", className: "bg-accent/15 text-accent" },
  ready: { label: "Ready to deploy", className: "bg-ok/15 text-ok" },
  failed: { label: "Failed", className: "bg-danger/15 text-danger" },
  stopped: { label: "Stopped", className: "bg-raised text-mute" },
  deployed: { label: "Deployed", className: "bg-ok/15 text-ok" },
  rolled_back: { label: "Rolled back", className: "bg-warn/15 text-warn" },
  discarded: { label: "Discarded", className: "bg-raised text-mute" },
};

const active = (status: WorkshopStatus) => status === "running" || status === "checking";

function StatusChip({ status }: { status: WorkshopStatus }) {
  const s = STATUS[status];
  return (
    <span className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-xs ${s.className}`}>
      {active(status) && <LoaderCircle size={11} className="animate-spin" aria-hidden="true" />}
      {s.label}
    </span>
  );
}

function Patch({ patch }: { patch: string }) {
  return (
    <pre className="max-h-[28rem] overflow-auto rounded-lg border border-line bg-bg p-3 font-mono text-xs leading-relaxed">
      {patch.split("\n").map((line, index) => {
        const tone = line.startsWith("+++") || line.startsWith("---")
          ? "text-mute"
          : line.startsWith("+")
            ? "text-ok"
            : line.startsWith("-")
              ? "text-danger"
              : line.startsWith("@@")
                ? "text-teal"
                : line.startsWith("diff ")
                  ? "text-ink font-semibold"
                  : "text-mute";
        return (
          <div key={index} className={tone}>
            {line || " "}
          </div>
        );
      })}
    </pre>
  );
}

function TaskDetail({ task, onChanged }: { task: WorkshopTask; onChanged: (task: WorkshopTask) => void }) {
  const [diff, setDiff] = useState<WorkshopDiff | null>(null);
  const [showPatch, setShowPatch] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [followUp, setFollowUp] = useState("");

  async function keepGoing() {
    setBusy("continue");
    setError(null);
    try {
      onChanged(await continueWorkshopTask(task.id, followUp));
      setFollowUp("");
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(null);
    }
  }

  useEffect(() => {
    if (active(task.status)) return;
    let cancelled = false;
    getWorkshopDiff(task.id).then(
      (d) => !cancelled && setDiff(d),
      () => !cancelled && setDiff(null),
    );
    return () => {
      cancelled = true;
    };
  }, [task.id, task.status]);

  async function act(action: WorkshopAction) {
    setBusy(action);
    setError(null);
    try {
      onChanged(await workshopAction(task.id, action));
    } catch (err) {
      // Deploy and roll back reload the backend; the answer can get lost on the way.
      if (action === "deploy" || action === "rollback") {
        for (let attempt = 0; attempt < 10; attempt++) {
          await new Promise((resolve) => setTimeout(resolve, 1500));
          try {
            const fresh = await getWorkshopTask(task.id);
            onChanged(fresh);
            if (fresh.status !== task.status) return;
            break;
          } catch {
            // backend still restarting
          }
        }
      }
      setError(describeError(err));
    } finally {
      setBusy(null);
      setConfirmDiscard(false);
    }
  }

  const touchesBackend = diff?.files.some((f) => f.path.startsWith("backend/")) ?? false;
  const before = task.screenshots.find((s) => s.name.startsWith("before-"));
  const after = task.screenshots.find((s) => s.name.startsWith("after-"));
  const plan = [...task.steps].reverse().find((s) => s.tool_name === "ws_plan" && s.ok)?.output ?? null;
  const others = task.screenshots.filter((s) => s !== before && s !== after);

  return (
    <article className="flex flex-col gap-4 rounded-xl border border-line bg-panel p-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-lg font-semibold leading-snug">{task.title}</h3>
          <p className="mt-1 text-xs text-mute">
            {formatListTime(task.created_at)}
            {task.model && ` · ${task.model}`}
            {task.branch && ` · ${task.branch}`}
          </p>
        </div>
        <StatusChip status={task.status} />
      </header>

      {task.request !== task.title && <p className="whitespace-pre-wrap text-sm text-mute">{task.request}</p>}

      {plan && (
        <section className="rounded-lg border border-line bg-bg/50 p-3 text-sm leading-relaxed">
          <h4 className="mb-1 text-xs font-medium uppercase tracking-wider text-mute">Plan</h4>
          <p className="whitespace-pre-wrap">{plan}</p>
        </section>
      )}

      {(task.steps.length > 0 || active(task.status)) && (
        <section>
          <h4 className="mb-2 text-xs font-medium uppercase tracking-wider text-mute">
            Steps {task.steps.length > 0 && `(${task.steps.length})`}
          </h4>
          <StepList steps={task.steps.map(stepView)} />
          {task.status === "running" && (
            <p className="flex items-center gap-2 text-sm text-mute">
              <LoaderCircle size={14} className="animate-spin" aria-hidden="true" />
              Working in the sandbox…
            </p>
          )}
          {task.status === "checking" && (
            <p className="flex items-center gap-2 text-sm text-mute">
              <LoaderCircle size={14} className="animate-spin" aria-hidden="true" />
              Running the final checks…
            </p>
          )}
        </section>
      )}

      {task.summary && (
        <section className="rounded-lg border border-line bg-bg/50 p-3 text-sm leading-relaxed">
          <h4 className="mb-1 text-xs font-medium uppercase tracking-wider text-mute">What it did</h4>
          <p className="whitespace-pre-wrap">{task.summary}</p>
        </section>
      )}

      {task.error && (
        <p role="alert" className="flex gap-2 rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-danger">
          <CircleAlert size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
          {task.error}
        </p>
      )}

      {task.checks && (
        <section className="flex flex-wrap gap-2">
          {[
            ...(task.checks.conflicts ? [{ label: "Clashes", text: "Clash markers left", check: task.checks.conflicts }] : []),
            { label: "TypeScript", text: null, check: task.checks.typescript },
            { label: "Tests", text: null, check: task.checks.tests },
          ].map(({ label, text, check }) => (
            <details key={label} className="group min-w-0 flex-1 basis-56 rounded-lg border border-line">
              <summary className={`flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-sm ${check.ok ? "text-ok" : "text-danger"} [&::-webkit-details-marker]:hidden`}>
                {check.ok ? <Check size={14} aria-hidden="true" /> : <X size={14} aria-hidden="true" />}
                {text ?? `${label} ${check.ok ? "passed" : "failed"}`}
              </summary>
              <pre className="max-h-48 overflow-auto whitespace-pre-wrap border-t border-line p-2 font-mono text-xs text-mute">
                {check.output || "No output."}
              </pre>
            </details>
          ))}
        </section>
      )}

      {(before || after || others.length > 0) && (
        <section>
          <h4 className="mb-2 text-xs font-medium uppercase tracking-wider text-mute">Screenshots</h4>
          <div className="grid gap-3 sm:grid-cols-2">
            {[before, after].filter(Boolean).map((shot) => (
              <a key={shot!.name} href={workshopShotUrl(task.id, shot!.name, task.finished_at)} target="_blank" rel="noopener noreferrer" className="group block">
                {/* eslint-disable-next-line @next/next/no-img-element -- served by the local backend */}
                <img src={workshopShotUrl(task.id, shot!.name, task.finished_at)} alt={`${shot!.label} the change`} className="w-full rounded-lg border border-line group-hover:border-accent/50" />
                <span className="mt-1 block text-xs text-mute">{shot!.label}</span>
              </a>
            ))}
          </div>
          {others.length > 0 && (
            <div className="mt-3 flex gap-2 overflow-x-auto pb-1">
              {others.map((shot) => (
                <a key={shot.name} href={workshopShotUrl(task.id, shot.name)} target="_blank" rel="noopener noreferrer" className="shrink-0">
                  {/* eslint-disable-next-line @next/next/no-img-element -- served by the local backend */}
                  <img src={workshopShotUrl(task.id, shot.name)} alt={shot.label} className="h-20 rounded-md border border-line hover:border-accent/50" />
                  <span className="mt-0.5 block text-[0.6875rem] text-mute">{shot.label}</span>
                </a>
              ))}
            </div>
          )}
        </section>
      )}

      {diff && diff.files.length > 0 && (
        <section>
          <div className="mb-2 flex items-center justify-between">
            <h4 className="text-xs font-medium uppercase tracking-wider text-mute">Changes</h4>
            <button type="button" onClick={() => setShowPatch((v) => !v)} className="text-xs text-accent hover:underline">
              {showPatch ? "Hide code" : "Show code"}
            </button>
          </div>
          <ul className="divide-y divide-line rounded-lg border border-line text-sm">
            {diff.files.map((file) => (
              <li key={file.path} className="flex items-center gap-3 px-3 py-1.5">
                <span className="min-w-0 flex-1 truncate font-mono text-xs">{file.path}</span>
                <span className="text-xs text-ok">+{file.added}</span>
                <span className="text-xs text-danger">−{file.removed}</span>
              </li>
            ))}
          </ul>
          {touchesBackend && (
            <p className="mt-2 flex items-center gap-1.5 text-xs text-warn">
              <CircleAlert size={13} aria-hidden="true" />
              This changes the backend. Read the code before deploying.
            </p>
          )}
          {showPatch && <div className="mt-2"><Patch patch={diff.patch} /></div>}
        </section>
      )}

      {task.can_continue && (
        <section className="rounded-lg border border-accent/30 bg-accent/5 p-3">
          <h4 className="text-sm font-medium">Keep working on it</h4>
          <p className="mt-0.5 text-xs leading-relaxed text-mute">
            Continues in the same sandbox, keeping the changes so far. The model is told what went wrong
            {task.checks && !task.checks.ok ? " (the errors above)" : ""}, plus anything you add here.
          </p>
          <div className="mt-2 flex flex-col gap-2 sm:flex-row sm:items-end">
            <label htmlFor={`follow-up-${task.id}`} className="sr-only">
              Extra instructions
            </label>
            <textarea
              id={`follow-up-${task.id}`}
              value={followUp}
              onChange={(event) => setFollowUp(event.target.value)}
              rows={2}
              placeholder="Anything to add? (optional) e.g. Put the toggle in the sidebar, not in Settings"
              className="min-w-0 flex-1 resize-y rounded-lg border border-line bg-bg px-3 py-2 text-sm outline-none placeholder:text-mute focus:border-accent/60"
            />
            <button
              type="button"
              onClick={() => void keepGoing()}
              disabled={busy !== null}
              className="flex shrink-0 items-center justify-center gap-1.5 rounded-lg bg-accent px-3.5 py-2 text-sm font-medium text-bg hover:opacity-90 disabled:opacity-50"
            >
              {busy === "continue" ? (
                <LoaderCircle size={14} className="animate-spin" aria-hidden="true" />
              ) : (
                <Play size={14} aria-hidden="true" />
              )}
              Continue
            </button>
          </div>
        </section>
      )}

      {task.can_update && (
        <section className="rounded-lg border border-warn/40 bg-warn/5 p-3">
          <h4 className="text-sm font-medium">Your app changed since this task started</h4>
          <p className="mt-0.5 text-xs leading-relaxed text-mute">
            Newer updates were added (for example, ones you pulled). If they touch the same code, Deploy will clash.
            Update combines this change with the latest version, lets the assistant sort out any clashes, and runs the
            checks again. Your app isn&apos;t changed until you deploy.
          </p>
          <button
            type="button"
            onClick={() => void act("update")}
            disabled={busy !== null}
            className="mt-2 flex items-center gap-1.5 rounded-lg bg-warn px-3.5 py-1.5 text-sm font-medium text-bg hover:opacity-90 disabled:opacity-50"
          >
            {busy === "update" ? (
              <LoaderCircle size={14} className="animate-spin" aria-hidden="true" />
            ) : (
              <GitMerge size={14} aria-hidden="true" />
            )}
            Update to the latest app
          </button>
        </section>
      )}

      {error && <p role="alert" className="text-sm text-danger">{error}</p>}

      <footer className="flex flex-wrap items-center gap-2 border-t border-line pt-4">
        {active(task.status) && (
          <button type="button" onClick={() => void act("stop")} disabled={busy !== null}
            className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm hover:border-danger/50 hover:text-danger disabled:opacity-50">
            <Square size={12} fill="currentColor" aria-hidden="true" />
            Stop
          </button>
        )}
        {task.status === "ready" && (
          <button type="button" onClick={() => void act("deploy")} disabled={busy !== null}
            className="flex items-center gap-1.5 rounded-lg bg-ok px-3.5 py-1.5 text-sm font-medium text-bg hover:opacity-90 disabled:opacity-50">
            {busy === "deploy" ? <LoaderCircle size={14} className="animate-spin" aria-hidden="true" /> : <Rocket size={14} aria-hidden="true" />}
            Deploy to my app
          </button>
        )}
        {task.status === "deployed" && (
          <button type="button" onClick={() => void act("rollback")} disabled={busy !== null}
            className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm hover:border-warn/50 hover:text-warn disabled:opacity-50">
            {busy === "rollback" ? <LoaderCircle size={14} className="animate-spin" aria-hidden="true" /> : <Undo2 size={14} aria-hidden="true" />}
            Roll back
          </button>
        )}
        {["ready", "failed", "stopped"].includes(task.status) &&
          (confirmDiscard ? (
            <span className="flex items-center gap-1 text-sm">
              <button type="button" onClick={() => void act("discard")} className="rounded-lg px-3 py-1.5 text-danger hover:bg-danger/10">
                Delete this attempt
              </button>
              <button type="button" onClick={() => setConfirmDiscard(false)} className="rounded-lg px-3 py-1.5 hover:bg-raised">
                Keep
              </button>
            </span>
          ) : (
            <button type="button" onClick={() => setConfirmDiscard(true)} disabled={busy !== null}
              className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm text-mute hover:text-ink disabled:opacity-50">
              <Trash2 size={13} aria-hidden="true" />
              Discard
            </button>
          ))}
        <span className="ml-auto text-xs text-mute">
          {task.status === "ready" && "Deploy merges this into your app; it reloads by itself."}
          {task.status === "deployed" && "Live in your app. Roll back undoes it."}
        </span>
      </footer>
    </article>
  );
}

interface Props {
  model: string;
  local: boolean;
}

/** The assistant improves this app in a sandbox; you review and deploy. */
export function WorkshopPage({ model, local }: Props) {
  const [overview, setOverview] = useState<WorkshopOverview | null>(null);
  const [selected, setSelected] = useState<WorkshopTask | null>(null);
  const [request, setRequest] = useState("");
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadOverview = useCallback(async () => {
    try {
      setOverview(await getWorkshop());
    } catch (err) {
      setError(describeError(err));
    }
  }, []);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  const selectedId = selected?.id ?? null;
  const selectedActive = selected ? active(selected.status) : false;

  // While a task runs, refresh it (and the list) every 1.5 s.
  useEffect(() => {
    if (selectedId === null || !selectedActive) return;
    const timer = window.setInterval(async () => {
      try {
        setSelected(await getWorkshopTask(selectedId));
      } catch {
        // try again on the next tick
      }
      void loadOverview();
    }, 1500);
    return () => window.clearInterval(timer);
  }, [selectedId, selectedActive, loadOverview]);

  async function open(id: number) {
    try {
      setSelected(await getWorkshopTask(id));
    } catch (err) {
      setError(describeError(err));
    }
  }

  async function start(event: FormEvent) {
    event.preventDefault();
    setStarting(true);
    setError(null);
    try {
      const task = await startWorkshopTask(request);
      setSelected(task);
      setRequest("");
      void loadOverview();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setStarting(false);
    }
  }

  const running = overview?.running != null;

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-6xl flex-col gap-6 px-4 py-6 md:py-8">
        <section className="relative overflow-hidden rounded-2xl border border-line bg-panel px-6 py-6 md:px-8">
          <div aria-hidden="true" className="pointer-events-none absolute -right-20 -top-24 size-72 rounded-full bg-warn/15 blur-3xl" />
          <div className="relative flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
            <div className="max-w-2xl">
              <h2 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
                <Hammer size={22} className="text-warn" aria-hidden="true" />
                Workshop
              </h2>
              <p className="mt-2 text-[0.9375rem] leading-relaxed text-mute">
                Ask the assistant to change this app. It works on a sandbox copy: it reads the code, edits it, runs
                the checks and looks at screenshots until it&apos;s done. Nothing changes in your app until you click
                Deploy, and Roll back undoes a deploy.
              </p>
            </div>
            <ul className="flex shrink-0 flex-col gap-1.5 text-xs text-mute">
              <li className="flex items-center gap-1.5"><ShieldCheck size={13} className="text-ok" aria-hidden="true" />Can&apos;t change its own safety rules or your keys</li>
              <li className="flex items-center gap-1.5"><FlaskConical size={13} className="text-teal" aria-hidden="true" />TypeScript and tests must pass</li>
              <li className="flex items-center gap-1.5"><GitMerge size={13} className="text-violet" aria-hidden="true" />Every change is a git commit you can undo</li>
            </ul>
          </div>

          <form onSubmit={start} className="relative mt-5 flex flex-col gap-2">
            <label htmlFor="workshop-request" className="text-sm font-medium">
              What should it change?
            </label>
            <textarea
              id="workshop-request"
              value={request}
              onChange={(event) => setRequest(event.target.value)}
              rows={3}
              placeholder="e.g. Make the chat bubbles rounder and give my messages a soft blue background"
              className="w-full resize-y rounded-lg border border-line bg-bg px-3 py-2 text-sm leading-relaxed outline-none placeholder:text-mute focus:border-accent/60"
            />
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="submit"
                disabled={starting || running || request.trim().length < 5}
                className="flex items-center gap-1.5 rounded-lg bg-warn px-4 py-2 text-sm font-medium text-bg hover:opacity-90 disabled:opacity-40"
              >
                {starting ? <LoaderCircle size={15} className="animate-spin" aria-hidden="true" /> : <Hammer size={15} aria-hidden="true" />}
                Start
              </button>
              <span className="text-xs text-mute">
                Uses {model}.{" "}
                {local
                  ? "Small local models manage small visual tweaks; for bigger changes pick Gemini 2.5 Pro at the top."
                  : "Your code is sent to Google while it works."}
              </span>
            </div>
            {running && <p className="text-xs text-mute">A task is running. Start another when it finishes.</p>}
            {overview?.dirty && (
              <p className="flex items-center gap-1.5 text-xs text-warn">
                <CircleAlert size={13} aria-hidden="true" />
                Your project has uncommitted changes. The sandbox starts from the last commit, and deploying may clash with them.
              </p>
            )}
            {overview && !overview.browser && (
              <p className="flex items-center gap-1.5 text-xs text-warn">
                <Ban size={13} aria-hidden="true" />
                No Edge or Chrome found, so the assistant can&apos;t take screenshots.
              </p>
            )}
            {error && <p role="alert" className="text-sm text-danger">{error}</p>}
          </form>
        </section>

        <div className="grid gap-6 lg:grid-cols-[18rem_1fr]">
          <section aria-labelledby="tasks-heading">
            <h3 id="tasks-heading" className="mb-2 text-xs font-medium uppercase tracking-wider text-mute">
              Tasks
            </h3>
            {overview && overview.tasks.length === 0 ? (
              <p className="rounded-xl border border-dashed border-line p-4 text-sm text-mute">No tasks yet.</p>
            ) : (
              <ul className="flex flex-col gap-1">
                {overview?.tasks.map((task) => (
                  <li key={task.id}>
                    <button
                      type="button"
                      onClick={() => void open(task.id)}
                      className={`flex w-full flex-col gap-1 rounded-lg px-3 py-2 text-left transition-colors ${
                        selected?.id === task.id ? "bg-raised" : "hover:bg-raised/60"
                      }`}
                    >
                      <span className="line-clamp-2 text-sm">{task.title}</span>
                      <span className="flex items-center gap-2 text-xs text-mute">
                        <StatusChip status={task.status} />
                        {formatListTime(task.created_at)}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section aria-label="Task">
            {selected ? (
              <TaskDetail
                key={selected.id}
                task={selected}
                onChanged={(task) => {
                  setSelected(task);
                  void loadOverview();
                }}
              />
            ) : (
              <p className="rounded-xl border border-dashed border-line p-8 text-center text-sm text-mute">
                Start a task above, or pick one from the list to see its steps, screenshots and changes.
              </p>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
