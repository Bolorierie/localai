"use client";

import { Calendar, ChevronLeft, ChevronRight, FolderOpen, ImageOff, MapPin, UserX, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { describeError, photoUrl, revealPhoto } from "@/lib/api";
import { photoDate, photoPlace } from "@/lib/photos";
import type { PhotoItem } from "@/lib/types";

/** An extra button in the viewer, e.g. "Not Bolor" when browsing someone's photos. */
export interface ViewerAction {
  label: string;
  run: (photo: PhotoItem) => Promise<void>;
}

interface Props {
  photos: PhotoItem[];
  index: number;
  onIndex: (index: number) => void;
  onClose: () => void;
  action?: ViewerAction;
}

/** Full-screen photo view. Arrow keys move between photos; Escape closes. */
export function PhotoViewer({ photos, index, onIndex, onClose, action }: Props) {
  const photo = photos[index];
  const closeRef = useRef<HTMLButtonElement>(null);
  const [note, setNote] = useState<string | null>(null);
  const [broken, setBroken] = useState(false);

  useEffect(() => {
    closeRef.current?.focus();
  }, []);

  useEffect(() => {
    setNote(null);
    setBroken(false);
  }, [index]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
      if (event.key === "ArrowLeft" && index > 0) onIndex(index - 1);
      if (event.key === "ArrowRight" && index < photos.length - 1) onIndex(index + 1);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [index, photos.length, onClose, onIndex]);

  if (!photo) return null;
  const date = photoDate(photo);
  const place = photoPlace(photo);

  async function reveal() {
    try {
      await revealPhoto(photo.id);
      setNote("Opened in File Explorer");
    } catch (error) {
      setNote(describeError(error));
    }
  }

  const navButton =
    "absolute top-1/2 flex size-10 -translate-y-1/2 items-center justify-center rounded-full bg-black/50 text-white/90 hover:bg-black/70";

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={photo.name}
      className="fixed inset-0 z-50 flex flex-col bg-black/90 backdrop-blur-sm"
      onClick={(event) => event.target === event.currentTarget && onClose()}
    >
      <div className="flex items-center gap-3 px-4 py-3 text-sm text-white/90">
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium">{photo.name}</p>
          <p className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-white/60">
            {date && (
              <span className="flex items-center gap-1">
                <Calendar size={12} aria-hidden="true" />
                {date}
                {photo.date_source === "file" && " (file date)"}
              </span>
            )}
            {place && (
              <span className="flex items-center gap-1">
                <MapPin size={12} aria-hidden="true" />
                {place}
              </span>
            )}
            <span>
              {index + 1} of {photos.length}
            </span>
          </p>
        </div>
        {note && <span className="hidden text-xs text-white/60 sm:inline">{note}</span>}
        {action && (
          <button
            type="button"
            onClick={async () => {
              try {
                await action.run(photo);
                onClose();
              } catch (error) {
                setNote(describeError(error));
              }
            }}
            className="flex shrink-0 items-center gap-1.5 rounded-md border border-white/20 px-2.5 py-1.5 text-xs hover:bg-white/10"
          >
            <UserX size={14} aria-hidden="true" />
            {action.label}
          </button>
        )}
        <button
          type="button"
          onClick={() => void reveal()}
          className="flex shrink-0 items-center gap-1.5 rounded-md border border-white/20 px-2.5 py-1.5 text-xs hover:bg-white/10"
        >
          <FolderOpen size={14} aria-hidden="true" />
          Show in folder
        </button>
        <button
          ref={closeRef}
          type="button"
          onClick={onClose}
          aria-label="Close"
          className="flex size-8 shrink-0 items-center justify-center rounded-md hover:bg-white/10"
        >
          <X size={18} aria-hidden="true" />
        </button>
      </div>

      <div
        className="relative flex min-h-0 flex-1 items-center justify-center px-4 pb-4"
        onClick={(event) => event.target === event.currentTarget && onClose()}
      >
        {broken ? (
          <div className="flex flex-col items-center gap-2 text-sm text-white/60">
            <ImageOff size={28} aria-hidden="true" />
            This photo could not be opened. It may have been moved or deleted.
          </div>
        ) : (
          // eslint-disable-next-line @next/next/no-img-element -- served by the local backend
          <img
            key={photo.id}
            src={photoUrl(photo.id, "preview")}
            alt={place ? `${photo.name}, ${place}` : photo.name}
            onError={() => setBroken(true)}
            className="max-h-full max-w-full rounded-md object-contain shadow-2xl"
          />
        )}
        {index > 0 && (
          <button type="button" onClick={() => onIndex(index - 1)} aria-label="Previous photo" className={`${navButton} left-4`}>
            <ChevronLeft size={20} aria-hidden="true" />
          </button>
        )}
        {index < photos.length - 1 && (
          <button type="button" onClick={() => onIndex(index + 1)} aria-label="Next photo" className={`${navButton} right-4`}>
            <ChevronRight size={20} aria-hidden="true" />
          </button>
        )}
      </div>
    </div>
  );
}
