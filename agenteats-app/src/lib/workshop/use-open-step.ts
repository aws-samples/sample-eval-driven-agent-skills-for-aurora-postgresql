import { useNavigate } from "@tanstack/react-router";
import type { MouseEvent } from "react";
import type { StepId } from "./steps";
import type { WeekId } from "./week";

/** Opens a step: a plain link to `?step=`, which the router takes over once the page has
 * hydrated, so the map and every step stay mounted and Back returns to the last step. Says
 * whether this page opened it; a modified click leaves the link to the browser. */
export function useOpenStep(lab: WeekId) {
  const navigate = useNavigate();
  return (step: StepId, event?: MouseEvent): boolean => {
    if (event && (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0))
      return false;
    event?.preventDefault();
    void navigate({
      to: "/lab/$eventId",
      params: { eventId: lab },
      search: { step },
      resetScroll: false,
    });
    return true;
  };
}
