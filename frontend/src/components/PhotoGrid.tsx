"use client";

import { ImageOff } from "lucide-react";
import { useState } from "react";
import { photoUrl } from "@/lib/api";
import { photoDate, photoPlace } from "@/lib/photos";
import type { PhotoItem } from "@/lib/types";
import { PhotoViewer, type ViewerAction } from "./PhotoViewer";

function Thumbnail({ photo, onOpen }: { photo: PhotoItem; onOpen: () => void }) {
  const [broken, setBroken] = useState(false);
  const date = photoDate(photo);
  const place = photoPlace(photo);
  const label = [photo.name, date, place].filter(Boolean).join(" · ");

  return (
    <button
      type="button"
      onClick={onOpen}
      title={label}
      aria-label={`Open ${label}`}
      className="group relative aspect-square overflow-hidden rounded-lg border border-line bg-raised focus-visible:outline-2"
    >
      {broken ? (
        <span className="flex h-full items-center justify-center text-mute">
          <ImageOff size={18} aria-hidden="true" />
        </span>
      ) : (
        // eslint-disable-next-line @next/next/no-img-element -- served by the local backend
        <img
          src={photoUrl(photo.id, "thumbnail")}
          alt=""
          loading="lazy"
          decoding="async"
          onError={() => setBroken(true)}
          className="h-full w-full object-cover transition duration-300 group-hover:scale-105"
        />
      )}
      {(date || place) && (
        <span className="pointer-events-none absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/80 to-transparent px-2 pb-1.5 pt-5 text-left text-[0.6875rem] leading-tight text-white opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
          {date && <span className="block">{date}</span>}
          {place && <span className="block truncate text-white/75">{place}</span>}
        </span>
      )}
    </button>
  );
}

interface Props {
  photos: PhotoItem[];
  /** Smaller tiles, for photos shown inside a chat reply. */
  compact?: boolean;
  /** An extra button in the full-screen viewer. */
  viewerAction?: ViewerAction;
}

/** A grid of photo thumbnails. Clicking one opens the full-screen viewer. */
export function PhotoGrid({ photos, compact = false, viewerAction }: Props) {
  const [open, setOpen] = useState<number | null>(null);
  if (photos.length === 0) return null;

  const columns = compact
    ? "grid-cols-3 sm:grid-cols-4"
    : "grid-cols-3 sm:grid-cols-4 md:grid-cols-5 lg:grid-cols-6";

  return (
    <>
      <div className={`grid gap-2 ${columns} ${compact ? "my-3" : ""}`}>
        {photos.map((photo, index) => (
          <Thumbnail key={photo.id} photo={photo} onOpen={() => setOpen(index)} />
        ))}
      </div>
      {open !== null && (
        <PhotoViewer
          photos={photos}
          index={open}
          onIndex={setOpen}
          onClose={() => setOpen(null)}
          action={viewerAction}
        />
      )}
    </>
  );
}
