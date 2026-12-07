import { useEffect, useState } from "react";
import { useCart } from "@/lib/cart";
import { isPreparedOrderLab, labForOrder } from "@/lib/prepared-orders";
import { readLastLab } from "./last-lab";
import type { WeekId } from "./week";

/** Navigation context only: a prepared bag, this order's lab, or the last lab visited.
 * Tracking an earlier order must not inherit a different bag's lab. */
export function useStorefrontLab(orderOnly = false): WeekId | null {
  const prepared = useCart((state) => state.preparedLab);
  const context = useCart((state) => state.orderLabContext);
  const order = useCart((state) => state.order);
  const [last, setLast] = useState<WeekId | null>(null);
  useEffect(() => {
    try {
      setLast(readLastLab(window.localStorage));
    } catch {
      /* The lab hub remains available when storage is refused. */
    }
  }, []);
  return (
    (!orderOnly && isPreparedOrderLab(prepared) ? prepared : null) ??
    labForOrder(context, order?.id ?? null) ??
    last
  );
}
