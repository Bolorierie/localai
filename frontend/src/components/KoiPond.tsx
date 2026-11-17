"use client";

import { useEffect, useRef } from "react";
import { createPond } from "@/lib/koi";

/**
 * Koi swimming behind the app. Clicking an empty spot (an element marked with
 * `data-pond`) drops food for them. It pauses while the tab is hidden and holds
 * still for people who prefer reduced motion.
 */
export function KoiPond() {
  const worldRef = useRef<HTMLCanvasElement>(null);
  const bokehRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const world = worldRef.current;
    const bokeh = bokehRef.current;
    if (!world || !bokeh) return;
    // The Workshop screenshots the app in a headless browser. Koi in random spots would make every
    // before/after pair look different, so the pond stays empty (and see-through) there; the switch
    // in Settings still shows the real choice.
    if (/headless/i.test(navigator.userAgent)) return;
    const pond = createPond(world, bokeh);
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");

    const update = () => {
      if (reduced.matches || document.hidden) {
        pond.stop();
        if (reduced.matches) pond.still();
      } else {
        pond.start();
      }
    };
    const onResize = () => pond.resize();
    const onClick = (event: MouseEvent) => {
      if (reduced.matches || event.button !== 0) return;
      const target = event.target;
      if (target instanceof HTMLElement && target.hasAttribute("data-pond")) pond.feed(event.clientX, event.clientY);
    };

    update();
    window.addEventListener("resize", onResize);
    window.addEventListener("click", onClick);
    document.addEventListener("visibilitychange", update);
    reduced.addEventListener("change", update);
    return () => {
      pond.stop();
      window.removeEventListener("resize", onResize);
      window.removeEventListener("click", onClick);
      document.removeEventListener("visibilitychange", update);
      reduced.removeEventListener("change", update);
    };
  }, []);

  return (
    <>
      <canvas ref={worldRef} aria-hidden="true" className="pointer-events-none fixed inset-0 -z-10 size-full opacity-70" />
      <canvas
        ref={bokehRef}
        aria-hidden="true"
        className="pointer-events-none fixed inset-0 -z-10 size-full opacity-25 blur-[10px]"
      />
    </>
  );
}
