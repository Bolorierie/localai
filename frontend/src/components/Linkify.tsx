import { Fragment } from "react";

// http(s) links and www. addresses inside plain text.
const URL_PATTERN = /\b(?:https?:\/\/|www\.)[^\s<>"'`]+/gi;
const TRAILING = /[.,;:!?)\]}'"»”’]+$/;

/** Plain text with any web addresses in it turned into links that open in a new tab. */
export function Linkify({ text, className = "" }: { text: string; className?: string }) {
  const parts: (string | { href: string; label: string })[] = [];
  let last = 0;
  for (const match of text.matchAll(URL_PATTERN)) {
    let label = match[0];
    const trailing = label.match(TRAILING)?.[0] ?? "";
    // Keep a closing bracket that belongs to the address, e.g. Wikipedia's "(disambiguation)".
    if (trailing && !(trailing.startsWith(")") && label.includes("("))) label = label.slice(0, -trailing.length);
    const start = match.index ?? 0;
    if (start > last) parts.push(text.slice(last, start));
    parts.push({ href: label.toLowerCase().startsWith("www.") ? `https://${label}` : label, label });
    last = start + label.length;
  }
  if (last < text.length) parts.push(text.slice(last));

  return (
    <>
      {parts.map((part, index) =>
        typeof part === "string" ? (
          <Fragment key={index}>{part}</Fragment>
        ) : (
          <a
            key={index}
            href={part.href}
            target="_blank"
            rel="noopener noreferrer"
            className={`break-all text-accent underline underline-offset-2 hover:opacity-80 ${className}`}
          >
            {part.label}
          </a>
        ),
      )}
    </>
  );
}
