import glossary from "../../../../workshop/labs/glossary.json" with { type: "json" };

/* The Incident Lab's glossary, `workshop/labs/glossary.json`: what a card step's `[[word]]`
 * means, shown on hover, keyboard focus or a tap. `action_cards.py` refuses a step whose word is
 * not here, and a word that names two terms. */

export type GlossaryEntry = { term: string; forms: readonly string[]; text: string };

export const GLOSSARY: readonly GlossaryEntry[] = glossary.terms;

const BY_WORD = new Map(
  GLOSSARY.flatMap((entry) =>
    [entry.term, ...entry.forms].map((word) => [word.toLowerCase(), entry] as const),
  ),
);

/** The entry a word in a step names, by its term or one of its forms, in any case. */
export function glossaryEntry(word: string): GlossaryEntry | undefined {
  return BY_WORD.get(word.toLowerCase());
}
