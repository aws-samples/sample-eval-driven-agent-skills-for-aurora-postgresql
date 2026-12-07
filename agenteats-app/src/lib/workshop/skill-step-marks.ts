/* Write skill's panel shows the participant's own SKILL.md as Code Editor does, and marks the
 * four things each Execution sequence step says (the approved prototype; guided panel design,
 * items 32 and 35): its tag, its owner, what finishes first and what is never done. The marks
 * are found with plain patterns in whatever the participant wrote, so a step written another way
 * is simply less marked; the colours exist only in the panel, never in the file. */

export type StepMark = "tag" | "owner" | "first" | "never";
export type MarkedPart = { text: string; mark: StepMark | null };

/** Each mark's pattern, in the order a conflict is settled: the earlier mark keeps its text. */
const PATTERNS: readonly [StepMark, RegExp][] = [
  ["tag", /^\s*\[[a-z0-9_]+\]/],
  ["never", /\b(?:Never|Do not)\b[^.]*\.?/],
  // An owner may be named in code font, as the runbooks write it: the `orders_cdc` owner.
  ["owner", /\b(?:the|its|each|every|a|an)\s+((?:`?[a-z][\w'’-]*`?\s){0,2}owners?)\b/i],
  ["first", /\b(?:wait until|until|before|once|after)\b[^.,;]*/i],
];

/** A step's text in order, each part with its mark or none. Every character is kept. */
export function markStep(text: string): MarkedPart[] {
  const spans: { start: number; end: number; mark: StepMark }[] = [];
  for (const [mark, pattern] of PATTERNS) {
    const found = pattern.exec(text);
    if (!found) continue;
    // A pattern's first group, when it has one, is the part to mark (an owner without its article).
    const value = (found[1] ?? found[0]).trim();
    const start = found.index + found[0].indexOf(value);
    const end = start + value.length;
    if (spans.some((span) => start < span.end && span.start < end)) continue;
    spans.push({ start, end, mark });
  }
  spans.sort((a, b) => a.start - b.start);
  const parts: MarkedPart[] = [];
  let at = 0;
  for (const span of spans) {
    if (span.start > at) parts.push({ text: text.slice(at, span.start), mark: null });
    parts.push({ text: text.slice(span.start, span.end), mark: span.mark });
    at = span.end;
  }
  if (at < text.length) parts.push({ text: text.slice(at), mark: null });
  return parts;
}

/** A SKILL.md's `## ` sections in order, each with its body as written (prompt comments and TODO
 * included), leaving out the front matter and the title. */
export function skillSections(markdown: string): { heading: string; body: string }[] {
  const sections: { heading: string; body: string[] }[] = [];
  for (const line of markdown.split("\n")) {
    const heading = /^## (.+)$/.exec(line);
    if (heading) sections.push({ heading: heading[1].trim(), body: [] });
    else sections.at(-1)?.body.push(line);
  }
  return sections.map((section) => ({
    heading: section.heading,
    body: section.body.join("\n").trim(),
  }));
}
