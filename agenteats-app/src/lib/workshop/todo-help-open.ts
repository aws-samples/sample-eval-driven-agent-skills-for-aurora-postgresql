/** A request to open the help with a TODO at one part of the lab (the section the participant
 * writes). Help hints, drafts and Insert are the same as when it is opened from its own
 * button; this only opens it and picks the part. */
export const TODO_HELP_OPEN_EVENT = "workshop:todo-help-open";

/** `section` is the `## ` heading of the part, such as `Execution sequence`. */
export type TodoHelpOpen = { lab: string; section: string };

export function requestTodoHelp(open: TodoHelpOpen): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent<TodoHelpOpen>(TODO_HELP_OPEN_EVENT, { detail: open }));
}
