/**
 * Splits a reply into the model's reasoning and its answer. Qwen models can send reasoning as
 * "<think>…</think> answer", as "… </think> answer" (opening tag missing), or, while still
 * streaming, as "<think>…" that has not closed yet.
 */
export function splitThinking(text: string): { thinking: string | null; answer: string; thinkingDone: boolean } {
  const full = text.match(/^\s*<think>([\s\S]*?)<\/think>\s*/);
  if (full) return { thinking: full[1].trim() || null, answer: text.slice(full[0].length), thinkingDone: true };

  const close = text.indexOf("</think>");
  if (close >= 0 && !text.includes("<think>")) {
    return {
      thinking: text.slice(0, close).trim() || null,
      answer: text.slice(close + "</think>".length).trimStart(),
      thinkingDone: true,
    };
  }

  const trimmed = text.trimStart();
  if (trimmed.startsWith("<think>")) {
    return { thinking: trimmed.slice("<think>".length).trim(), answer: "", thinkingDone: false };
  }
  // "<thi" at the very start of a stream: not decided yet, show nothing rather than a broken tag.
  if (trimmed.length > 0 && "<think>".startsWith(trimmed)) return { thinking: "", answer: "", thinkingDone: false };

  return { thinking: null, answer: text, thinkingDone: true };
}
