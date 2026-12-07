import { startTransition, useEffect, useState } from "react";
import { loadWeek, type WeekEntry, type WeekId } from "./week";

export function useWeek() {
  const [result, setResult] = useState<Awaited<ReturnType<typeof loadWeek>> | null>(null);
  const [generation, setGeneration] = useState(0);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let current = true;
    void loadWeek().then((value) => {
      if (current) {
        // Evidence can arrive before the lazy map finishes hydrating. Preserve
        // its server-rendered frame and the participant's scroll position.
        startTransition(() => {
          setResult(value);
          setLoading(false);
        });
      }
    });
    return () => {
      current = false;
    };
  }, [generation]);
  return {
    result,
    loading,
    refresh: () => {
      setLoading(true);
      setGeneration((value) => value + 1);
    },
    entry: (id: WeekId): WeekEntry | undefined =>
      result?.state === "ok"
        ? result.value.scenarios.find((row) => row.scenario === id)
        : undefined,
  };
}
