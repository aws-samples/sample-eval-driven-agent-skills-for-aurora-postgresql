import { glossaryEntry, type GlossaryEntry } from "./glossary";

/* A card step's markup (`action_cards.check_steps`): `{Label}` is a label on the screen, shown
 * bold; `[[word]]` a glossary term, shown with its definition; backticks a code span. Anything
 * else is plain text. */

export type StepPart =
  | { kind: "text"; text: string }
  | { kind: "code"; text: string }
  | { kind: "label"; text: string }
  | { kind: "term"; text: string; entry: GlossaryEntry };

const MARKS = /(`[^`]*`|\{[^{}]+\}|\[\[[^[\]]+\]\])/;

/** A step split into its parts, in order. A `[[word]]` the glossary lacks stays plain text. */
export function stepParts(step: string): StepPart[] {
  return step
    .split(MARKS)
    .filter((part) => part !== "")
    .map((part): StepPart => {
      if (part.startsWith("`")) return { kind: "code", text: part.slice(1, -1) };
      if (part.startsWith("{")) return { kind: "label", text: part.slice(1, -1) };
      if (part.startsWith("[[")) {
        const text = part.slice(2, -2);
        const entry = glossaryEntry(text);
        return entry ? { kind: "term", text, entry } : { kind: "text", text };
      }
      return { kind: "text", text: part };
    });
}

/** A step as plain words, as a screen reader's summary or a copied line reads it. */
export function stepPlain(step: string): string {
  return stepParts(step)
    .map((part) => part.text)
    .join("");
}
