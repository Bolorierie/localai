"use client";

import { Check, Download, LoaderCircle, Plus, ShieldCheck, Trash2, UserRound, Users, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import {
  addPersonFaces,
  createPerson,
  deletePerson,
  describeError,
  faceUrl,
  listFaces,
  setupFaces,
} from "@/lib/api";
import type { FaceItem, Person, PhotoStatus } from "@/lib/types";

const PAGE = 60;

function megabytes(bytes: number): string {
  return (bytes / 1024 / 1024).toFixed(bytes < 10 * 1024 * 1024 ? 1 : 0);
}

function Avatar({ person, size = "size-12" }: { person: Person; size?: string }) {
  const [broken, setBroken] = useState(false);
  return (
    <span className={`flex ${size} shrink-0 items-center justify-center overflow-hidden rounded-full bg-raised ring-1 ring-line`}>
      {person.cover_face_id && !broken ? (
        // eslint-disable-next-line @next/next/no-img-element -- served by the local backend
        <img src={faceUrl(person.cover_face_id)} alt="" onError={() => setBroken(true)} className="h-full w-full object-cover" />
      ) : (
        <UserRound size={20} className="text-mute" aria-hidden="true" />
      )}
    </span>
  );
}

type PickerMode = { kind: "new" } | { kind: "add"; person: Person };

/** Pick a few faces of one person: for a new person, or to teach the app more about someone. */
function FacePicker({
  mode,
  hasMe,
  onDone,
  onCancel,
}: {
  mode: PickerMode;
  hasMe: boolean;
  onDone: (status: PhotoStatus) => void;
  onCancel: () => void;
}) {
  const [faces, setFaces] = useState<FaceItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [name, setName] = useState("");
  const [isMe, setIsMe] = useState(!hasMe);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (offset: number) => {
    setLoading(true);
    try {
      const page = await listFaces(offset, PAGE);
      setFaces((current) => (offset === 0 ? page.faces : [...current, ...page.faces]));
      setTotal(page.total);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(0);
  }, [load]);

  function toggle(id: number) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const ids = [...selected];
      onDone(mode.kind === "new" ? await createPerson(name, ids, isMe) : await addPersonFaces(mode.person.id, ids));
    } catch (err) {
      setError(describeError(err));
      setSaving(false);
    }
  }

  const canSave = selected.size > 0 && (mode.kind === "add" || name.trim().length > 0) && !saving;

  return (
    <div className="mt-4 rounded-xl border border-accent/30 bg-bg/40 p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <h4 className="font-medium">
            {mode.kind === "new" ? "Who is this?" : `More faces of ${mode.person.name}`}
          </h4>
          <p className="mt-1 text-sm text-mute">
            Click 3–5 clear faces of the same person, from different photos if you can. Every other photo where
            they appear is then found automatically.
          </p>
        </div>
        <button type="button" onClick={onCancel} aria-label="Close" className="shrink-0 rounded p-1 text-mute hover:bg-raised hover:text-ink">
          <X size={16} aria-hidden="true" />
        </button>
      </div>

      {mode.kind === "new" && (
        <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-center">
          <label htmlFor="person-name" className="sr-only">
            Name
          </label>
          <input
            id="person-name"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder={isMe ? "Your name" : "Their name, e.g. Mom"}
            maxLength={60}
            className="min-w-0 flex-1 rounded-lg border border-line bg-panel px-3 py-2 text-sm outline-none placeholder:text-mute focus:border-accent/60 sm:max-w-xs"
          />
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={isMe} onChange={(event) => setIsMe(event.target.checked)} className="size-4 accent-[var(--color-accent)]" />
            This is me
          </label>
        </div>
      )}

      {faces.length === 0 && !loading ? (
        <p className="mt-4 rounded-lg border border-dashed border-line p-4 text-sm text-mute">
          No unnamed faces to pick from right now.
        </p>
      ) : (
        <div className="mt-4 grid grid-cols-5 gap-2 sm:grid-cols-8 md:grid-cols-10" role="group" aria-label="Faces">
          {faces.map((face) => {
            const on = selected.has(face.id);
            return (
              <button
                key={face.id}
                type="button"
                onClick={() => toggle(face.id)}
                aria-pressed={on}
                aria-label={`Face ${face.id}${on ? ", selected" : ""}`}
                className={`relative aspect-square overflow-hidden rounded-full ring-2 transition ${
                  on ? "ring-accent" : "ring-transparent hover:ring-line"
                }`}
              >
                {/* eslint-disable-next-line @next/next/no-img-element -- served by the local backend */}
                <img src={faceUrl(face.id)} alt="" loading="lazy" className="h-full w-full object-cover" />
                {on && (
                  <span className="absolute inset-0 flex items-center justify-center bg-accent/35">
                    <Check size={18} className="text-white drop-shadow" aria-hidden="true" />
                  </span>
                )}
              </button>
            );
          })}
        </div>
      )}

      <div className="mt-4 flex flex-wrap items-center gap-2">
        {faces.length < total && (
          <button
            type="button"
            onClick={() => void load(faces.length)}
            disabled={loading}
            className="rounded-lg border border-line px-3 py-1.5 text-sm hover:bg-raised disabled:opacity-50"
          >
            Show more faces
          </button>
        )}
        {loading && <LoaderCircle size={15} className="animate-spin text-mute" aria-hidden="true" />}
        <span className="ml-auto text-sm text-mute">{selected.size} selected</span>
        <button type="button" onClick={onCancel} className="rounded-lg px-3 py-1.5 text-sm hover:bg-raised">
          Cancel
        </button>
        <button
          type="button"
          onClick={() => void save()}
          disabled={!canSave}
          className="flex items-center gap-1.5 rounded-lg bg-accent px-3.5 py-1.5 text-sm font-medium text-bg hover:opacity-90 disabled:opacity-40"
        >
          {saving && <LoaderCircle size={14} className="animate-spin" aria-hidden="true" />}
          Save
        </button>
      </div>
      {error && <p role="alert" className="mt-2 text-sm text-danger">{error}</p>}
    </div>
  );
}

interface Props {
  status: PhotoStatus;
  selected: Person | null;
  onSelect: (person: Person | null) => void;
  onStatus: (status: PhotoStatus) => void;
}

/** Set up face recognition, then name people and filter photos by who is in them. */
export function PeopleSection({ status, selected, onSelect, onStatus }: Props) {
  const [picker, setPicker] = useState<PickerMode | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmForget, setConfirmForget] = useState(false);
  const faces = status.faces;
  const hasMe = status.people.some((p) => p.is_me);

  async function run(change: () => Promise<PhotoStatus>) {
    setError(null);
    try {
      onStatus(await change());
    } catch (err) {
      setError(describeError(err));
    }
  }

  if (!faces.opencv) {
    return (
      <p className="rounded-xl border border-line bg-panel p-4 text-sm text-mute">
        Recognizing people needs the opencv-python-headless package. Run{" "}
        <code className="font-mono text-xs">pip install -r requirements.txt</code> and restart the backend.
      </p>
    );
  }

  if (!faces.models_ready) {
    const progress = faces.download_bytes ? faces.downloaded_bytes / faces.download_bytes : 0;
    return (
      <section aria-labelledby="people-heading" className="relative overflow-hidden rounded-xl border border-line bg-panel p-5">
        <div aria-hidden="true" className="pointer-events-none absolute -right-16 -top-20 size-56 rounded-full bg-violet/15 blur-3xl" />
        <div className="relative flex flex-col gap-3 sm:flex-row sm:items-start">
          <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-violet/15 text-violet ring-1 ring-violet/25">
            <Users size={20} aria-hidden="true" />
          </span>
          <div className="min-w-0 flex-1">
            <h3 id="people-heading" className="font-semibold">
              Find photos of people
            </h3>
            <p className="mt-1 text-sm leading-relaxed text-mute">
              Show the app a few photos of yourself (and family), then ask for &ldquo;photos of me in Shanghai&rdquo;.
              This downloads two face models once (about {megabytes(faces.download_bytes)} MB) from OpenCV&apos;s model
              library. After that everything runs on this PC; faces never leave it.
            </p>
            {faces.downloading ? (
              <div role="status" className="mt-3">
                <div className="flex justify-between text-xs text-mute">
                  <span className="flex items-center gap-1.5">
                    <LoaderCircle size={13} className="animate-spin" aria-hidden="true" />
                    Downloading face models
                  </span>
                  <span className="tabular-nums">
                    {megabytes(faces.downloaded_bytes)} / {megabytes(faces.download_bytes)} MB
                  </span>
                </div>
                <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-raised">
                  <div className="h-full rounded-full bg-violet transition-[width]" style={{ width: `${progress * 100}%` }} />
                </div>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => void run(setupFaces)}
                className="mt-3 flex items-center gap-1.5 rounded-lg bg-violet px-3.5 py-2 text-sm font-medium text-bg hover:opacity-90"
              >
                <Download size={15} aria-hidden="true" />
                Set up face recognition
              </button>
            )}
            {(faces.download_error || error) && (
              <p role="alert" className="mt-2 text-sm text-danger">
                {faces.download_error ?? error}
              </p>
            )}
          </div>
        </div>
      </section>
    );
  }

  const scanning = status.indexing && status.phase === "faces";

  return (
    <section aria-labelledby="people-heading" className="rounded-xl border border-line bg-panel p-4">
      <div className="flex items-center justify-between gap-3">
        <h3 id="people-heading" className="text-xs font-medium uppercase tracking-wider text-mute">
          People
        </h3>
        <span className="text-xs text-mute">
          {faces.faces_found.toLocaleString()} faces in {faces.photos_scanned.toLocaleString()} photos
          {faces.photos_scanned < faces.photos_total && " so far"}
        </span>
      </div>

      <div className="mt-3 flex flex-wrap gap-3">
        {status.people.map((person) => {
          const active = selected?.id === person.id;
          return (
            <button
              key={person.id}
              type="button"
              onClick={() => onSelect(active ? null : person)}
              aria-pressed={active}
              className={`flex w-24 flex-col items-center gap-1.5 rounded-xl p-2 text-center transition-colors ${
                active ? "bg-accent/15 ring-1 ring-accent/50" : "hover:bg-raised"
              }`}
            >
              <Avatar person={person} size="size-14" />
              <span className="w-full truncate text-sm font-medium">{person.name}</span>
              <span className="text-[0.6875rem] text-mute">
                {person.is_me ? "You · " : ""}
                {person.photo_count} photo{person.photo_count === 1 ? "" : "s"}
              </span>
            </button>
          );
        })}
        <button
          type="button"
          onClick={() => setPicker({ kind: "new" })}
          disabled={faces.faces_found === 0}
          className="flex w-24 flex-col items-center gap-1.5 rounded-xl p-2 text-center text-mute hover:bg-raised hover:text-ink disabled:opacity-40"
        >
          <span className="flex size-14 items-center justify-center rounded-full border border-dashed border-line">
            <Plus size={20} aria-hidden="true" />
          </span>
          <span className="text-sm">{hasMe ? "Add person" : "Add yourself"}</span>
        </button>
      </div>

      {status.people.length === 0 && !picker && (
        <p className="mt-2 text-sm text-mute">
          {faces.faces_found > 0
            ? "Start with yourself: pick a few photos where your face is clear."
            : scanning
              ? "Looking for faces in your photos…"
              : "No faces found in these photos yet."}
        </p>
      )}

      {selected && !picker && (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3 text-sm">
          <span className="text-mute">
            Showing photos of <span className="text-ink">{selected.name}</span>. Wrong match? Open the photo and choose
            &ldquo;Not {selected.name}&rdquo;.
          </span>
          <span className="ml-auto flex gap-2">
            <button
              type="button"
              onClick={() => setPicker({ kind: "add", person: selected })}
              className="rounded-lg border border-line px-3 py-1.5 hover:bg-raised"
            >
              Add more faces
            </button>
            {confirmForget ? (
              <>
                <button
                  type="button"
                  onClick={() => {
                    setConfirmForget(false);
                    onSelect(null);
                    void run(() => deletePerson(selected.id));
                  }}
                  className="rounded-lg px-3 py-1.5 text-danger hover:bg-danger/10"
                >
                  Forget {selected.name}
                </button>
                <button type="button" onClick={() => setConfirmForget(false)} className="rounded-lg px-3 py-1.5 hover:bg-raised">
                  Keep
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={() => setConfirmForget(true)}
                aria-label={`Forget ${selected.name}`}
                title="Forget this person (photos are not touched)"
                className="rounded-lg p-1.5 text-mute hover:bg-raised hover:text-danger"
              >
                <Trash2 size={15} aria-hidden="true" />
              </button>
            )}
          </span>
        </div>
      )}

      {picker && (
        <FacePicker
          mode={picker}
          hasMe={hasMe}
          onCancel={() => setPicker(null)}
          onDone={(next) => {
            setPicker(null);
            onStatus(next);
            const person =
              picker.kind === "add"
                ? next.people.find((p) => p.id === picker.person.id)
                : next.people.find((p) => !status.people.some((old) => old.id === p.id));
            if (person) onSelect(person);
          }}
        />
      )}

      {error && <p role="alert" className="mt-2 text-sm text-danger">{error}</p>}
      <p className="mt-3 flex items-center gap-1.5 text-xs text-mute">
        <ShieldCheck size={13} className="text-ok" aria-hidden="true" />
        Face matching runs on this PC. Faces and names never leave it.
      </p>
    </section>
  );
}
