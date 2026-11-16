"use client";

import {
  CircleAlert,
  FolderPlus,
  Images,
  LoaderCircle,
  MapPin,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  addPhotoFolder,
  describeError,
  getPhotoPlaces,
  getPhotoStatus,
  reindexPhotos,
  rejectPersonPhoto,
  removePhotoFolder,
  searchPhotos,
} from "@/lib/api";
import type { PhotoItem, PhotoPlace, PhotoStatus } from "@/lib/types";
import { PeopleSection } from "./PeopleSection";
import { PhotoGrid } from "./PhotoGrid";

const PAGE_SIZE = 60;

const folderName = (path: string) => path.split(/[\\/]/).filter(Boolean).pop() ?? path;

/** Choose photo folders, watch indexing, and browse photos by place and year. */
export function PhotosPage() {
  const [status, setStatus] = useState<PhotoStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [places, setPlaces] = useState<PhotoPlace[]>([]);

  const [query, setQuery] = useState("");
  const [year, setYear] = useState<number | null>(null);
  const [personId, setPersonId] = useState<number | null>(null);
  const person = status?.people.find((p) => p.id === personId) ?? null;
  const personName = person?.name ?? null;
  const [results, setResults] = useState<PhotoItem[]>([]);
  const [total, setTotal] = useState(0);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  const [folderInput, setFolderInput] = useState("");
  const [folderError, setFolderError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [confirmRemove, setConfirmRemove] = useState<number | null>(null);

  const wasIndexing = useRef(false);

  const loadStatus = useCallback(async () => {
    try {
      setStatus(await getPhotoStatus());
      setStatusError(null);
    } catch (error) {
      setStatusError(describeError(error));
    }
  }, []);

  const loadPlaces = useCallback(async () => {
    try {
      setPlaces(await getPhotoPlaces());
    } catch {
      setPlaces([]);
    }
  }, []);

  useEffect(() => {
    void loadStatus();
    void loadPlaces();
  }, [loadStatus, loadPlaces]);

  // While indexing or downloading face models, check progress every second; refresh the photos when done.
  const busy = (status?.indexing ?? false) || (status?.faces.downloading ?? false);
  useEffect(() => {
    if (wasIndexing.current && !busy) {
      void loadPlaces();
      setRefreshKey((k) => k + 1);
    }
    wasIndexing.current = busy;
    if (!busy) return;
    const timer = window.setInterval(() => void loadStatus(), 1000);
    return () => window.clearInterval(timer);
  }, [busy, loadStatus, loadPlaces]);

  useEffect(() => {
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      setSearching(true);
      try {
        const found = await searchPhotos({ place: query, year, person: personName, limit: PAGE_SIZE });
        if (cancelled) return;
        setResults(found.photos);
        setTotal(found.total);
        setSearchError(null);
      } catch (error) {
        if (!cancelled) setSearchError(describeError(error));
      } finally {
        if (!cancelled) setSearching(false);
      }
    }, 300);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [query, year, personName, refreshKey]);

  async function loadMore() {
    setSearching(true);
    try {
      const found = await searchPhotos({
        place: query,
        year,
        person: personName,
        limit: PAGE_SIZE,
        offset: results.length,
      });
      setResults((current) => [...current, ...found.photos]);
      setTotal(found.total);
    } catch (error) {
      setSearchError(describeError(error));
    } finally {
      setSearching(false);
    }
  }

  async function addFolder(path: string) {
    if (!path.trim()) return;
    setAdding(true);
    setFolderError(null);
    try {
      setStatus(await addPhotoFolder(path));
      setFolderInput("");
    } catch (error) {
      setFolderError(describeError(error));
    } finally {
      setAdding(false);
    }
  }

  async function removeFolder(id: number) {
    setConfirmRemove(null);
    try {
      setStatus(await removePhotoFolder(id));
      void loadPlaces();
      setRefreshKey((k) => k + 1);
    } catch (error) {
      setFolderError(describeError(error));
    }
  }

  async function rescan() {
    try {
      setStatus(await reindexPhotos());
    } catch (error) {
      setStatusError(describeError(error));
    }
  }

  function onSubmitFolder(event: FormEvent) {
    event.preventDefault();
    void addFolder(folderInput);
  }

  const hasFolders = (status?.folders.length ?? 0) > 0;
  const progress = status && status.total > 0 ? Math.min(1, status.scanned / status.total) : 0;

  const folderForm = (
    <form onSubmit={onSubmitFolder} className="flex flex-col gap-2 sm:flex-row">
      <label htmlFor="photo-folder" className="sr-only">
        Folder path
      </label>
      <input
        id="photo-folder"
        value={folderInput}
        onChange={(event) => setFolderInput(event.target.value)}
        placeholder="C:\Users\you\Pictures"
        spellCheck={false}
        className="min-w-0 flex-1 rounded-lg border border-line bg-bg px-3 py-2 font-mono text-sm outline-none placeholder:text-mute focus:border-accent/60"
      />
      <button
        type="submit"
        disabled={adding || !folderInput.trim()}
        className="flex items-center justify-center gap-1.5 rounded-lg bg-accent px-3.5 py-2 text-sm font-medium text-bg hover:opacity-90 disabled:opacity-40"
      >
        {adding ? (
          <LoaderCircle size={15} className="animate-spin" aria-hidden="true" />
        ) : (
          <FolderPlus size={15} aria-hidden="true" />
        )}
        Add folder
      </button>
    </form>
  );

  const suggestions = status && status.suggested.length > 0 && (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <span className="text-mute">Quick add:</span>
      {status.suggested.map((path) => (
        <button
          key={path}
          type="button"
          onClick={() => void addFolder(path)}
          title={path}
          className="flex items-center gap-1 rounded-full border border-line px-2.5 py-1 hover:border-accent/50 hover:bg-raised"
        >
          <Plus size={13} className="text-accent" aria-hidden="true" />
          {folderName(path)}
        </button>
      ))}
    </div>
  );

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-5xl flex-col gap-6 px-4 py-6 md:py-8">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="text-2xl font-semibold tracking-tight">Photos</h2>
            {status && hasFolders && (
              <p className="mt-1 text-sm text-mute">
                {status.photos.toLocaleString()} photos · {status.with_location.toLocaleString()} with a location ·{" "}
                {status.with_camera_date.toLocaleString()} with a camera date
              </p>
            )}
          </div>
          {hasFolders && (
            <button
              type="button"
              onClick={() => void rescan()}
              disabled={status?.indexing}
              className="flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm hover:bg-raised disabled:opacity-50"
            >
              <RefreshCw size={14} aria-hidden="true" />
              Rescan folders
            </button>
          )}
        </div>

        {statusError && (
          <p role="alert" className="flex items-center gap-2 rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-sm text-danger">
            <CircleAlert size={15} aria-hidden="true" />
            {statusError}
          </p>
        )}

        {status?.indexing && (
          <div role="status" className="rounded-xl border border-accent/30 bg-accent/10 p-4">
            <div className="flex items-center justify-between gap-3 text-sm">
              <span className="flex min-w-0 items-center gap-2">
                <LoaderCircle size={15} className="shrink-0 animate-spin text-accent" aria-hidden="true" />
                {status.phase === "faces" ? (
                  <span className="truncate">Finding faces in your photos</span>
                ) : (
                  <span className="truncate">
                    Reading photos in <span className="font-mono text-xs">{status.current_folder ?? "…"}</span>
                  </span>
                )}
              </span>
              <span className="shrink-0 tabular-nums text-mute">
                {status.scanned.toLocaleString()} / {status.total.toLocaleString()}
              </span>
            </div>
            <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-bg/60">
              <div className="h-full rounded-full bg-accent transition-[width]" style={{ width: `${progress * 100}%` }} />
            </div>
          </div>
        )}

        {status?.error && !status.indexing && (
          <p role="alert" className="rounded-lg border border-warn/40 bg-warn/10 px-3 py-2 text-sm text-warn">
            {status.error}
          </p>
        )}

        {status && !hasFolders ? (
          <section className="relative overflow-hidden rounded-2xl border border-line bg-panel px-6 py-8 md:px-8">
            <div aria-hidden="true" className="pointer-events-none absolute -right-20 -top-24 size-72 rounded-full bg-ok/15 blur-3xl" />
            <div className="relative flex max-w-xl flex-col gap-4">
              <span className="flex size-11 items-center justify-center rounded-xl bg-ok/15 text-ok ring-1 ring-ok/25">
                <Images size={22} aria-hidden="true" />
              </span>
              <div>
                <h3 className="text-xl font-semibold">Find any photo by place and date</h3>
                <p className="mt-2 text-[0.9375rem] leading-relaxed text-mute">
                  Add the folders where your photos live. I read where and when each photo was taken from the photo
                  itself, so you can ask things like &ldquo;my photos from Shanghai in 2024&rdquo;. Your photos are
                  never changed or uploaded.
                </p>
              </div>
              {folderForm}
              {suggestions}
              {folderError && <p role="alert" className="text-sm text-danger">{folderError}</p>}
            </div>
          </section>
        ) : (
          status && (
            <section aria-labelledby="folders-heading" className="rounded-xl border border-line bg-panel p-4">
              <h3 id="folders-heading" className="text-xs font-medium uppercase tracking-wider text-mute">
                Folders
              </h3>
              <ul className="mt-2 divide-y divide-line">
                {status.folders.map((folder) => (
                  <li key={folder.id} className="flex items-center gap-3 py-2 text-sm">
                    <Images size={15} className="shrink-0 text-mute" aria-hidden="true" />
                    <span className="min-w-0 flex-1 truncate font-mono text-xs" title={folder.path}>
                      {folder.path}
                    </span>
                    <span className="shrink-0 tabular-nums text-xs text-mute">
                      {folder.needs_index ? "waiting…" : `${folder.photo_count.toLocaleString()} photos`}
                    </span>
                    {confirmRemove === folder.id ? (
                      <span className="flex shrink-0 items-center gap-1 text-xs">
                        <button
                          type="button"
                          onClick={() => void removeFolder(folder.id)}
                          className="rounded px-2 py-1 text-danger hover:bg-danger/10"
                        >
                          Remove from search
                        </button>
                        <button type="button" onClick={() => setConfirmRemove(null)} className="rounded px-2 py-1 hover:bg-raised">
                          Keep
                        </button>
                      </span>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setConfirmRemove(folder.id)}
                        aria-label={`Remove ${folder.path} from photo search`}
                        title="Remove from photo search (your files are not touched)"
                        className="shrink-0 rounded p-1.5 text-mute hover:bg-raised hover:text-danger"
                      >
                        <Trash2 size={14} aria-hidden="true" />
                      </button>
                    )}
                  </li>
                ))}
              </ul>
              <div className="mt-3 flex flex-col gap-2">
                {folderForm}
                {suggestions}
                {folderError && <p role="alert" className="text-sm text-danger">{folderError}</p>}
              </div>
            </section>
          )
        )}

        {status && hasFolders && (
          <PeopleSection
            status={status}
            selected={person}
            onSelect={(p) => setPersonId(p?.id ?? null)}
            onStatus={(next) => {
              setStatus(next);
              setRefreshKey((k) => k + 1);
            }}
          />
        )}

        {hasFolders && (
          <section aria-labelledby="browse-heading" className="flex flex-col gap-4">
            <h3 id="browse-heading" className="sr-only">
              Browse photos
            </h3>
            <div className="flex flex-col gap-2 sm:flex-row">
              <div className="relative min-w-0 flex-1">
                <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-mute" aria-hidden="true" />
                <label htmlFor="photo-place" className="sr-only">
                  Place
                </label>
                <input
                  id="photo-place"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="Search by place, e.g. Shanghai or Japan"
                  className="w-full rounded-lg border border-line bg-panel py-2 pl-9 pr-3 text-sm outline-none placeholder:text-mute focus:border-accent/60"
                />
              </div>
              <label htmlFor="photo-year" className="sr-only">
                Year
              </label>
              <select
                id="photo-year"
                value={year ?? ""}
                onChange={(event) => setYear(event.target.value ? Number(event.target.value) : null)}
                className="rounded-lg border border-line bg-panel px-3 py-2 text-sm outline-none focus:border-accent/60"
              >
                <option value="">All years</option>
                {status?.years.map((y) => (
                  <option key={y.year} value={y.year}>
                    {y.year} ({y.count.toLocaleString()})
                  </option>
                ))}
              </select>
            </div>

            {places.length > 0 && (
              <div className="flex flex-wrap gap-2" aria-label="Places">
                {places.map((p) => {
                  const active = query.trim().toLowerCase() === p.place.toLowerCase();
                  // Big cities come back as districts ("Yangpu"); show the city too.
                  const city = p.region && !p.region.startsWith(p.place) ? p.region : null;
                  return (
                    <button
                      key={`${p.place}-${p.region}-${p.country}`}
                      type="button"
                      onClick={() => setQuery(active ? "" : p.place)}
                      aria-pressed={active}
                      className={`flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs transition-colors ${
                        active ? "border-accent/60 bg-accent/15 text-ink" : "border-line text-mute hover:border-accent/40 hover:text-ink"
                      }`}
                    >
                      <MapPin size={12} aria-hidden="true" />
                      {p.place}
                      {city && <span>· {city}</span>}
                      {p.country && <span className="text-mute">· {p.country}</span>}
                      <span className="tabular-nums text-mute">{p.count}</span>
                    </button>
                  );
                })}
              </div>
            )}

            <div className="flex items-center justify-between text-sm text-mute">
              <span aria-live="polite">
                {searching && results.length === 0
                  ? "Searching…"
                  : `${total.toLocaleString()} photo${total === 1 ? "" : "s"}${personName ? ` of ${personName}` : ""}${query.trim() ? ` in ${query.trim()}` : ""}${year ? ` from ${year}` : ""}`}
              </span>
              {searching && results.length > 0 && <LoaderCircle size={14} className="animate-spin" aria-hidden="true" />}
            </div>

            {searchError && <p role="alert" className="text-sm text-danger">{searchError}</p>}

            {results.length > 0 ? (
              <PhotoGrid
                photos={results}
                viewerAction={
                  person
                    ? {
                        label: `Not ${person.name}`,
                        run: async (photo) => {
                          setStatus(await rejectPersonPhoto(person.id, photo.id));
                          setRefreshKey((k) => k + 1);
                        },
                      }
                    : undefined
                }
              />
            ) : (
              !searching && (
                <p className="rounded-xl border border-dashed border-line p-6 text-center text-sm text-mute">
                  {query.trim()
                    ? "No photos found there. Only photos that store their location (most phone camera photos) can be found by place."
                    : status?.indexing
                      ? "Photos will appear here as they are read."
                      : "No photos in these folders yet."}
                </p>
              )
            )}

            {results.length < total && (
              <button
                type="button"
                onClick={() => void loadMore()}
                disabled={searching}
                className="self-center rounded-lg border border-line px-4 py-2 text-sm hover:bg-raised disabled:opacity-50"
              >
                Show more
              </button>
            )}
          </section>
        )}

        <p className="flex items-start gap-2 pb-2 text-xs text-mute">
          <ShieldCheck size={14} className="mt-0.5 shrink-0 text-ok" aria-hidden="true" />
          Photos are read on this PC only and never changed. Search uses the place and date stored in each photo,
          and faces of the people you set up.
          {status && !status.place_names && " Place names need the reverse_geocoder package (pip install -r requirements.txt)."}
          {status && !status.heic && " iPhone .heic photos need the pillow-heif package."}
        </p>
      </div>
    </div>
  );
}
