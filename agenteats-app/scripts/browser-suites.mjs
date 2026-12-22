// The browser suites CI runs, and how many parts each is shared between. A long suite's parts
// together run every step it has (suite-steps.mjs); a suite with one part always runs whole.
export const BROWSER_SUITES = {
  journey: 3,
  walk: 3,
  fasttrack: 3,
  chat: 1,
  clickthrough: 1,
  scenarios: 1,
  food: 1,
  motion: 1,
  induction: 1,
};

/** Every job to run, longest suites first: `{ suite: "walk", part: "2/3" }`. */
export function browserJobs(suites = Object.keys(BROWSER_SUITES)) {
  return suites.flatMap((suite) => {
    const of = BROWSER_SUITES[suite];
    if (!of)
      throw new Error(
        `Unknown suite ${suite}; choose from ${Object.keys(BROWSER_SUITES).join(", ")}`,
      );
    return Array.from({ length: of }, (_, index) => ({ suite, part: `${index + 1}/${of}` }));
  });
}
