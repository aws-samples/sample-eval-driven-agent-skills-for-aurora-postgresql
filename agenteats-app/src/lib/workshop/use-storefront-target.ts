import { useEffect, useState } from "react";
import { useCart } from "@/lib/cart";
import { storefrontTarget } from "./steps";
import { fetchLatestOrder } from "./storefront-live";

/** Where Open storefront goes from the lab: the customer's order tracker once the participant
 * has placed an order, else the storefront. It reads the order this tab already holds, or
 * asks for the latest one once; until that answers, it is the storefront. */
export function useStorefrontTarget(): "/track" | "/" {
  const held = useCart((state) => state.order);
  const [placed, setPlaced] = useState(false);
  useEffect(() => {
    if (held) return;
    let active = true;
    void fetchLatestOrder().then((outcome) => {
      if (active && outcome.state === "ok" && outcome.value) setPlaced(true);
    });
    return () => {
      active = false;
    };
  }, [held]);
  return storefrontTarget(Boolean(held) || placed);
}
