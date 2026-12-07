import { useEffect, useState } from "react";

/** The current time, once a second while `active`, like the induction wait. */
export function useNow(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    let timer: ReturnType<typeof setTimeout>;
    const tick = () => {
      setNow(Date.now());
      timer = setTimeout(tick, 1_000);
    };
    tick();
    return () => clearTimeout(timer);
  }, [active]);
  return now;
}
