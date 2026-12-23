import { useCallback, useEffect, useRef, useState } from "react";
import type { SignalClock } from "./signal-clock";

/** How long a replay of the whole window takes. */
const REPLAY_MS = 7_000;

/** The moment the live signals show: null for now, otherwise an instant the participant chose or
 * the replay reached. It is an instant, not a place on the graph, so a new reading arriving
 * meanwhile does not move the participant off the minute they are reading. */
export function useSignalReplay() {
  const [moment, setMoment] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const frame = useRef(0);
  const halt = useCallback(() => cancelAnimationFrame(frame.current), []);
  useEffect(() => halt, [halt]);
  const hold = (next: number | null) => {
    halt();
    setPlaying(false);
    setMoment(next);
  };
  const play = ({ start, end }: SignalClock) => {
    halt();
    let now = moment === null || moment >= end ? start : Math.max(start, moment);
    let last: number | null = null;
    const step = (time: number) => {
      now += last === null ? 0 : ((time - last) / REPLAY_MS) * (end - start);
      last = time;
      if (now >= end) {
        setPlaying(false);
        setMoment(null);
        return;
      }
      setMoment(now);
      frame.current = requestAnimationFrame(step);
    };
    setPlaying(true);
    setMoment(now);
    frame.current = requestAnimationFrame(step);
  };
  return { moment, playing, play, hold };
}
