/** A request to open the visible task's Help sheet at Your commands, on one command's record.
 * The sheet opens and scrolls there; nothing is saved or run. */
export const COMMANDS_OPEN_EVENT = "workshop:commands-open";

/** `record` is the run journal record's name, which the trace marks with `data-record`. */
export type CommandsOpen = { record: string };

export function requestCommands(open: CommandsOpen): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent<CommandsOpen>(COMMANDS_OPEN_EVENT, { detail: open }));
}
