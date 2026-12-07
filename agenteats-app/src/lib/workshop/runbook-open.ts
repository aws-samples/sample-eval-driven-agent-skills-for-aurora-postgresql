/** A request to show the lab's runbook in Write skill's left panel at one heading. The panel
 * switches to its Runbook view and scrolls there; nothing is saved or run. */
export const RUNBOOK_OPEN_EVENT = "workshop:runbook-open";

/** `heading` is a `## ` heading of the lab's `runbook.md`, without the marks. */
export type RunbookOpen = { lab: string; heading: string };

export function requestRunbook(open: RunbookOpen): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent<RunbookOpen>(RUNBOOK_OPEN_EVENT, { detail: open }));
}

/** The runbook headings every lab shares and the editor's hints and help link to;
 * `runbook-open.test.ts` checks each against all three runbooks. */
export const RUNBOOK_SECTIONS = [
  "Use when",
  "Supported actions",
  "Stop and escalate",
  "Rollback",
  "Verify recovery",
] as const;

/** The `## ` headings of a runbook, in order, outside code fences. */
export function runbookHeadings(markdown: string): string[] {
  let fenced = false;
  const found: string[] = [];
  for (const line of markdown.split("\n")) {
    if (line.trimStart().startsWith("```")) fenced = !fenced;
    const heading = fenced ? null : /^## (.+)$/.exec(line);
    if (heading) found.push(heading[1].trim());
  }
  return found;
}

/** A piece of a hint's text: plain, or the runbook heading it sends the reader to. */
export type HintPart = { text: string; heading?: string };

/** Splits a hint that says "Open labs/<NN>/runbook.md at <Heading>" so the reader can open that
 * heading in the panel instead of a file in Code Editor. The heading is the longest of
 * `headings` that follows "at". A hint without the phrase comes back whole. */
export function linkRunbookMentions(
  text: string,
  headings: readonly string[] = RUNBOOK_SECTIONS,
): HintPart[] {
  const found = /Open labs\/[\w-]+\/runbook\.md at /.exec(text);
  if (!found) return [{ text }];
  const after = found.index + found[0].length;
  const heading = [...headings]
    .sort((a, b) => b.length - a.length)
    .find((candidate) => text.startsWith(candidate, after));
  if (!heading) return [{ text }];
  const parts: HintPart[] = [
    { text: `Open the runbook at ${heading}`, heading },
    { text: text.slice(after + heading.length) },
  ];
  return found.index > 0 ? [{ text: text.slice(0, found.index) }, ...parts] : parts;
}
