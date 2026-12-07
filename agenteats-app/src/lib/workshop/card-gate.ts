import { createContext, useContext } from "react";

/** What holds the open card's action until its learning check is answered, or null. The card's
 * own controls read it and say it beside the button they disable. */
export const CardGateContext = createContext<string | null>(null);

export function useCardGate(): string | null {
  return useContext(CardGateContext);
}
