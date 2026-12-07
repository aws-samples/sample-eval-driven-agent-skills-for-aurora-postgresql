/* Where keyboard focus goes back to when a tour closes. A tour moves focus into its card (or the
 * ringed control) at every stop, and its card is removed when the tour ends, which drops focus on
 * the page body. The control the participant had before the tour is held here and given the
 * focus back, unless the participant has moved on to somewhere else of their own. */

export type FocusTarget = {
  readonly isConnected: boolean;
  focus(options?: { preventScroll?: boolean }): void;
};

export type FocusReturn = {
  /** Remembers `active` as the place to go back to; a second call while one is held does nothing. */
  hold(active: FocusTarget | null): void;
  /** Gives the held control the focus when `lost` (focus is on the body or in the tour), then
   * forgets it; returns whether focus moved. A control that left the page is skipped. */
  release(lost: boolean): boolean;
};

export function focusReturn(): FocusReturn {
  let held: FocusTarget | null = null;
  return {
    hold(active) {
      if (held === null) held = active;
    },
    release(lost) {
      const target = held;
      held = null;
      if (!lost || target === null || !target.isConnected) return false;
      target.focus({ preventScroll: true });
      return true;
    },
  };
}
