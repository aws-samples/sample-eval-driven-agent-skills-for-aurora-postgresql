/* What Evaluate shows of the reviewers before the participant has committed to a guess. A quote or
 * a reason can rule out the guess's options ("Growing the pools would only pin more connections"),
 * and Your guess first sits beside the results until the sentence is committed, so every surface
 * that shows a reviewer's quote or reason reads this one gate. The grades themselves (Pass,
 * Partial, Fail) are not the guess's answer and stay. */

export const QUOTES_AFTER_GUESS = "The reviewers' quotes open after you write your guess.";

export type GuessGate = {
  /** The flipped check's quote beside the result. */
  heroQuote: boolean;
  /** Why? on a check that changed, and its panel. */
  whyPanels: boolean;
  /** A grade opening the reviewers' reasons and quotes (table, strip, Scorecards, Trace marks). */
  gradeEvidence: boolean;
  /** The Trace's and the answers dialog's marks on the quoted sentences, and each check's reasons. */
  answerMarks: boolean;
  /** The sentence under the table that says how to read the quotes. */
  tableCaption: string;
};

/** The surfaces open once the guess is committed, and none before. */
export function guessGate(committed: boolean): GuessGate {
  return {
    heroQuote: committed,
    whyPanels: committed,
    gradeEvidence: committed,
    answerMarks: committed,
    tableCaption: committed ? "Select a result to read their quotes." : QUOTES_AFTER_GUESS,
  };
}
