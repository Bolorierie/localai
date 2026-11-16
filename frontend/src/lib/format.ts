const TIME_ZONE = "Asia/Ulaanbaatar";

const timeFormat = new Intl.DateTimeFormat(undefined, {
  timeZone: TIME_ZONE,
  hour: "2-digit",
  minute: "2-digit",
});

const dayFormat = new Intl.DateTimeFormat(undefined, {
  timeZone: TIME_ZONE,
  month: "short",
  day: "numeric",
});

const dayYearFormat = new Intl.DateTimeFormat(undefined, {
  timeZone: TIME_ZONE,
  year: "numeric",
  month: "short",
  day: "numeric",
});

const dateKeyFormat = new Intl.DateTimeFormat("en-CA", {
  timeZone: TIME_ZONE,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

function parse(iso: string): Date | null {
  // SQLite timestamps without timezone markers are treated as UTC.
  const normalized = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(iso)
    ? iso
    : `${iso}Z`;

  const date = new Date(normalized);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function formatTime(iso: string): string {
  const date = parse(iso);
  return date ? timeFormat.format(date) : "";
}

export function formatListTime(iso: string): string {
  const date = parse(iso);
  if (!date) return "";

  const now = new Date();

  if (dateKeyFormat.format(date) === dateKeyFormat.format(now)) {
    return timeFormat.format(date);
  }

  const dateYear = dateKeyFormat.format(date).slice(0, 4);
  const currentYear = dateKeyFormat.format(now).slice(0, 4);

  return dateYear === currentYear
    ? dayFormat.format(date)
    : dayYearFormat.format(date);
}

const hourFormat = new Intl.DateTimeFormat("en-US", { timeZone: TIME_ZONE, hour: "numeric", hourCycle: "h23" });
const longDateFormat = new Intl.DateTimeFormat("en-US", {
  timeZone: TIME_ZONE,
  weekday: "long",
  month: "long",
  day: "numeric",
});

export function greetingFor(date: Date): string {
  const hour = Number(hourFormat.format(date));
  if (hour < 5) return "Working late?";
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

export function formatLongDate(date: Date): string {
  return longDateFormat.format(date);
}

export function formatGigabytes(bytes: number): string {
  const gb = bytes / 1024 ** 3;
  return gb >= 100 ? gb.toFixed(0) : gb.toFixed(1);
}

/** "qwen3:4b" -> "Qwen3 4B" */
export function formatModel(raw: string | null): string {
  if (!raw) return "Qwen3 4B";

  const [name, tag] = raw.split(":");
  const title = name.charAt(0).toUpperCase() + name.slice(1);

  return tag ? `${title} ${tag.toUpperCase()}` : title;
}

export function deriveName(content: string): string {
  const flat = content.replace(/\s+/g, " ").trim();
  return flat.length > 48 ? `${flat.slice(0, 47)}…` : flat;
}