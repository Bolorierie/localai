import type { PhotoItem } from "./types";

const dateFormat = new Intl.DateTimeFormat("en-US", { year: "numeric", month: "short", day: "numeric" });

/** "2024-05-03 14:22" -> "May 3, 2024". Camera time is shown as recorded, with no timezone conversion. */
export function photoDate(photo: PhotoItem): string | null {
  const match = photo.taken_at?.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!match) return null;
  return dateFormat.format(new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
}

/** "Huangpu, Shanghai, China"; the region is left out when it repeats the place ("Shanghai Shi"). */
export function photoPlace(photo: PhotoItem): string | null {
  const parts = [photo.place];
  if (photo.region && photo.place && !photo.region.startsWith(photo.place)) parts.push(photo.region);
  parts.push(photo.country);
  const label = parts.filter(Boolean).join(", ");
  return label || null;
}

export function uniquePhotos(photos: PhotoItem[]): PhotoItem[] {
  const seen = new Set<number>();
  return photos.filter((photo) => (seen.has(photo.id) ? false : (seen.add(photo.id), true)));
}
