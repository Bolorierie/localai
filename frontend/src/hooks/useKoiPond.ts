import { useSyncExternalStore } from "react";

// Whether the koi pond swims behind the chat. On by default, remembered in this browser.
const KEY = "localai.koiPond";
const listeners = new Set<() => void>();
let chosen: boolean | null = null; // picked in this tab, in case the browser blocks storage

function stored(): boolean {
  try {
    return window.localStorage.getItem(KEY) !== "off";
  } catch {
    return true;
  }
}

function snapshot(): boolean {
  // The Workshop screenshots the app in a headless browser. Koi in random spots
  // would make every before/after pair look different, so they stay away there.
  if (/headless/i.test(navigator.userAgent)) return false;
  return chosen ?? stored();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  const onStorage = (event: StorageEvent) => {
    if (event.key !== KEY) return;
    chosen = null; // changed in another tab
    listener();
  };
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}

export function setKoiPond(on: boolean) {
  chosen = on;
  try {
    window.localStorage.setItem(KEY, on ? "on" : "off");
  } catch {
    // storage is blocked: it still applies until the page is closed
  }
  listeners.forEach((listener) => listener());
}

export function useKoiPond(): boolean {
  return useSyncExternalStore(subscribe, snapshot, () => false);
}
