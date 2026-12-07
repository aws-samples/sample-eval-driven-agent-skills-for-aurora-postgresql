import { useEffect, useState, type ReactNode } from "react";
import { cn } from "@/lib/utils";

/** How long the left panel stays ringed after it switches to a file to edit. */
export const PANEL_CUE_MS = 2_200;

/** Rings the left panel for a moment as it appears, so a participant who pressed a button on the
 * right sees that the panel on the left is now where they type. The ring is a plain outline that
 * fades with a transition; under reduced motion it shows and goes without fading. It mounts when
 * the view switches, so each switch rings it once. */
export function PanelCue({ children }: { children: ReactNode }) {
  const [on, setOn] = useState(true);
  useEffect(() => {
    const timer = setTimeout(() => setOn(false), PANEL_CUE_MS);
    return () => clearTimeout(timer);
  }, []);
  return (
    <div
      data-panel-cue={on ? "on" : "off"}
      className={cn(
        "flex min-h-0 flex-1 flex-col rounded-card ring-2 transition-shadow duration-700 motion-reduce:transition-none",
        on ? "ring-ink" : "ring-transparent",
      )}
    >
      {children}
    </div>
  );
}
