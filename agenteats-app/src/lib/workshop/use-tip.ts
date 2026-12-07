import { useEffect, useId, useReducer, useRef } from "react";

/** Whether a mouse event came from the pointer moving. A page that changes under a resting
 * pointer makes the browser send entry events with no movement, and those must not open a tip. */
export function pointerMoved(event: { movementX: number; movementY: number }): boolean {
  return event.movementX !== 0 || event.movementY !== 0;
}

export type TipState = { hover: boolean; focus: boolean; pinned: boolean; dismissed: boolean };
export type TipEvent =
  | { type: "move"; moved: boolean }
  | { type: "leave" }
  | { type: "focus"; visible: boolean }
  | { type: "blur" }
  | { type: "click" }
  | { type: "escape" }
  | { type: "outside" };

export const TIP_CLOSED: TipState = { hover: false, focus: false, pinned: false, dismissed: false };

export function tipShown(state: TipState): boolean {
  return !state.dismissed && (state.hover || state.focus || state.pinned);
}

/** How a tip answers the pointer, the keyboard and clicks. A pointer that moves onto the button
 * opens it once per entry, so moving on over it does not undo Escape or a closing click; leaving
 * the button or the focus going elsewhere lets it open again. */
export function tipReducer(state: TipState, event: TipEvent): TipState {
  switch (event.type) {
    case "move":
      return state.hover || !event.moved ? state : { ...state, hover: true, dismissed: false };
    case "leave":
      return { ...state, hover: false, dismissed: false };
    case "focus":
      return event.visible ? { ...state, focus: true } : state;
    case "blur":
      return { ...state, focus: false, dismissed: false };
    case "click":
      return state.pinned
        ? { ...state, pinned: false, dismissed: true }
        : { ...state, pinned: true, dismissed: false };
    case "escape":
      return { ...state, pinned: false, dismissed: true };
    case "outside":
      return { ...state, pinned: false };
  }
}

/** A short explanation on a real button: shown on hover, on keyboard focus and on a click or
 * tap, and gone on Escape, a second click or a press elsewhere. `root` wraps the button and the
 * bubble; spread `trigger` on the button. */
export function useTip() {
  const tipId = useId();
  const root = useRef<HTMLSpanElement>(null);
  const [state, dispatch] = useReducer(tipReducer, TIP_CLOSED);
  const shown = tipShown(state);
  useEffect(() => {
    if (!shown) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") dispatch({ type: "escape" });
    };
    const onPointer = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) dispatch({ type: "outside" });
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [shown]);
  const trigger = {
    "aria-expanded": shown,
    "aria-describedby": shown ? tipId : undefined,
    onMouseMove: (event: { movementX: number; movementY: number }) =>
      dispatch({ type: "move", moved: pointerMoved(event) }),
    onMouseLeave: () => dispatch({ type: "leave" }),
    onFocus: (event: { currentTarget: HTMLElement }) =>
      dispatch({ type: "focus", visible: event.currentTarget.matches(":focus-visible") }),
    onBlur: () => dispatch({ type: "blur" }),
    onClick: () => dispatch({ type: "click" }),
  };
  return { root, shown, tipId, trigger };
}
