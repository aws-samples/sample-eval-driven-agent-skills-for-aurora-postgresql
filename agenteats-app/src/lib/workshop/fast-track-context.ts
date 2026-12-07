import { createContext, useContext } from "react";
import type { FastTrack } from "./use-fast-track";

/** The lab's fast track, from `WeekNotebook`: Friday and Sunday only. */
export const FastTrackContext = createContext<FastTrack | null>(null);

export function useOptionalFastTrack(): FastTrack | null {
  return useContext(FastTrackContext);
}
