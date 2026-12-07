/* Write skill's editor changes one `## ` section of SKILL.md at a time. The file is cut into
 * lines, a section's draft is its body without the prompt comment `init` wrote, and putting a
 * draft back replaces only that section's body lines: the front matter, the other sections, the
 * prompt comment and the final newline are the same bytes. */

type Span = { heading: string; start: number; end: number };

/** Where each `## ` heading's body lies in `lines`, outside code fences: the lines after the
 * heading up to the next heading (or the end), as a half-open range. */
function spans(lines: readonly string[]): Span[] {
  const found: Span[] = [];
  let fenced = false;
  lines.forEach((line, index) => {
    if (line.trimStart().startsWith("```")) fenced = !fenced;
    const heading = fenced ? null : /^## (.+)$/.exec(line);
    if (!heading) return;
    const last = found.at(-1);
    if (last) last.end = index;
    found.push({ heading: heading[1].trim(), start: index + 1, end: lines.length });
  });
  return found;
}

const blank = (line: string) => line.trim() === "";

/** A section body taken apart: the lines the participant writes (`core`), the blank lines around
 * them, and where the prompt comment sits so it can go back to the same place. */
type Body = {
  lead: string[];
  core: string[];
  trail: string[];
  comment: string[];
  anchor: "lead" | "core" | "trail" | "none";
  offset: number;
};

function takeApart(body: readonly string[]): Body {
  const first = body.findIndex((line) => line.trimStart().startsWith("<!--"));
  let last = -1;
  if (first >= 0) {
    last = body.findIndex((line, index) => index >= first && line.includes("-->"));
    if (last < 0) last = body.length - 1;
  }
  const comment = first >= 0 ? body.slice(first, last + 1) : [];
  const rest = first >= 0 ? [...body.slice(0, first), ...body.slice(last + 1)] : [...body];
  let lead = 0;
  while (lead < rest.length && blank(rest[lead])) lead += 1;
  let tail = rest.length;
  while (tail > lead && blank(rest[tail - 1])) tail -= 1;
  const core = rest.slice(lead, tail);
  const parts = { lead: rest.slice(0, lead), core, trail: rest.slice(tail), comment };
  if (first < 0) return { ...parts, anchor: "none", offset: 0 };
  if (first <= lead) return { ...parts, anchor: "lead", offset: first };
  if (first < tail) return { ...parts, anchor: "core", offset: first - lead };
  return { ...parts, anchor: "trail", offset: first - tail };
}

function putTogether(parts: Body, core: readonly string[]): string[] {
  const rest = [...parts.lead, ...core, ...parts.trail];
  if (!parts.comment.length) return rest;
  const base =
    parts.anchor === "lead"
      ? 0
      : parts.anchor === "core"
        ? parts.lead.length
        : parts.lead.length + core.length;
  const length = parts.anchor === "lead" ? parts.lead.length : core.length;
  const size = parts.anchor === "trail" ? parts.trail.length : length;
  const at = base + Math.min(parts.offset, size);
  return [...rest.slice(0, at), ...parts.comment, ...rest.slice(at)];
}

function find(markdown: string, heading: string) {
  const lines = markdown.split("\n");
  const span = spans(lines).find((item) => item.heading === heading);
  return span ? { lines, span } : null;
}

/** The text of a section's draft: what is written under its heading, without the prompt comment
 * and the blank lines around it. Null when the file has no such section. */
export function sectionDraft(markdown: string, heading: string): string | null {
  const found = find(markdown, heading);
  if (!found) return null;
  const { lines, span } = found;
  return takeApart(lines.slice(span.start, span.end)).core.join("\n");
}

/** `markdown` with one section's draft replaced; every other byte stays. Null when the file has
 * no such section. */
export function withSectionDraft(markdown: string, heading: string, draft: string): string | null {
  const found = find(markdown, heading);
  if (!found) return null;
  const { lines, span } = found;
  const body = lines.slice(span.start, span.end);
  const next = putTogether(takeApart(body), draft === "" ? [] : draft.split("\n"));
  return [...lines.slice(0, span.start), ...next, ...lines.slice(span.end)].join("\n");
}

/** `markdown` with each draft in `drafts` put under its heading; a heading the file lacks is
 * skipped. */
export function withDrafts(markdown: string, drafts: Readonly<Record<string, string>>): string {
  let text = markdown;
  for (const [heading, draft] of Object.entries(drafts))
    text = withSectionDraft(text, heading, draft) ?? text;
  return text;
}

/** The drafts of `headings` in `markdown`, for the headings it has. */
export function draftsOf(markdown: string, headings: readonly string[]): Record<string, string> {
  const drafts: Record<string, string> = {};
  for (const heading of headings) {
    const draft = sectionDraft(markdown, heading);
    if (draft !== null) drafts[heading] = draft;
  }
  return drafts;
}

/** The headings whose draft differs from what `markdown` holds now. */
export function changedHeadings(
  markdown: string,
  drafts: Readonly<Record<string, string>>,
): string[] {
  return Object.entries(drafts)
    .filter(([heading, draft]) => sectionDraft(markdown, heading) !== draft)
    .map(([heading]) => heading);
}

/** Every `## ` section of the file in order, each with its body exactly as written. */
export function sectionBodies(markdown: string): { heading: string; body: string }[] {
  const lines = markdown.split("\n");
  return spans(lines).map((span) => ({
    heading: span.heading,
    body: lines.slice(span.start, span.end).join("\n"),
  }));
}

/** Each section's 1-based lines, from its heading to the line before the next heading
 * inclusive, for placing a lint finding in its section. */
export function sectionLines(markdown: string): { heading: string; from: number; to: number }[] {
  return spans(markdown.split("\n")).map((span) => ({
    heading: span.heading,
    from: span.start,
    to: span.end,
  }));
}

/** A prompt split after its first sentence: what shows, and what folds under it. */
export function promptParts(prompt: string): [string, string] {
  const text = prompt.trim();
  const match = /^(.+?[.!?])\s+(?=[A-Z"([])/.exec(text);
  return match ? [match[1], text.slice(match[0].length)] : [text, ""];
}
