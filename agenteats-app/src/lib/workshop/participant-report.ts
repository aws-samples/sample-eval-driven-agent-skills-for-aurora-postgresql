import { z } from "zod/v3";
import contract from "../../../../workshop/exercises/report-contract.json" with { type: "json" };

export const REPORT_LIMIT = 32_000;
const hash = z.string().regex(/^[a-f0-9]{64}$/);
const suiteSchema = z
  .object({
    suite: z.enum(["practice", "regression"]),
    completed_at: z.string().datetime({ offset: true }),
    result_file: z.string().regex(/^result-(practice|regression)-[a-f0-9]{12}\.json$/),
    freeze: z
      .string()
      .regex(/^freeze-[a-f0-9]{12}\.json$/)
      .nullable(),
    passed: z.boolean(),
    outcomes: z
      .array(z.object({ case: z.string().max(100), passed: z.boolean() }).strict())
      .min(1)
      .max(40),
  })
  .strict();

export const participantReportSchema = z
  .object({
    schema_version: z.literal(1),
    evidence_kind: z.literal("authored_practice"),
    scenario: z.enum(["midweek", "friday", "superbowl"]),
    exported_at: z.string().datetime({ offset: true }),
    artifacts: z.object({ "evaluator.py": hash, "SKILL.md": hash }).strict(),
    suites: z.array(suiteSchema).min(1).max(2),
    history: z
      .object({ results: z.number().int().min(1), failed: z.number().int().min(0) })
      .strict(),
    agent_invoked: z.literal(false),
    skill_semantics_evaluated: z.literal(false),
    live_recovery: z.literal(false),
  })
  .strict()
  .superRefine((report, ctx) => {
    const unique = new Set(report.suites.map((suite) => suite.suite)).size === report.suites.length;
    const consistent = report.suites.every((suite) => {
      const expected: readonly string[] = contract[report.scenario][suite.suite];
      return (
        suite.outcomes.length === expected.length &&
        new Set(suite.outcomes.map((row) => row.case)).size === expected.length &&
        suite.outcomes.every((row) => expected.includes(row.case)) &&
        suite.passed === suite.outcomes.every((row) => row.passed) &&
        suite.result_file.startsWith(`result-${suite.suite}-`) &&
        (suite.suite === "regression" ? suite.freeze !== null : suite.freeze === null)
      );
    });
    if (
      !unique ||
      !consistent ||
      report.history.failed > report.history.results ||
      report.history.results < report.suites.length
    ) {
      ctx.addIssue({
        code: "custom",
        message: "The report's cases, suites or totals are inconsistent.",
      });
    }
  });

export type ParticipantReport = z.infer<typeof participantReportSchema>;

export function parseParticipantReport(text: string, scenario: string): ParticipantReport {
  if (text.length > REPORT_LIMIT)
    throw new Error("This report is too large. Export it again with workshop.py submit.");
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    throw new Error("Choose the report JSON produced by workshop.py submit.");
  }
  const parsed = participantReportSchema.safeParse(raw);
  if (!parsed.success)
    throw new Error(
      "This report is incomplete or incompatible. Run the current workshop checks and export a new report.",
    );
  if (parsed.data.scenario !== scenario)
    throw new Error(
      `This report belongs to ${parsed.data.scenario}. Open that incident to import it.`,
    );
  return parsed.data;
}

export function decodeReportFragment(fragment: string): string | null {
  if (!fragment.startsWith("#exercise=")) return null;
  const encoded = fragment.slice("#exercise=".length);
  if (encoded.length > REPORT_LIMIT || !/^[A-Za-z0-9_-]+$/.test(encoded))
    throw new Error(
      "The return link is incomplete. Open the entire link or import the report JSON.",
    );
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(
      Uint8Array.from(atob(encoded.replaceAll("-", "+").replaceAll("_", "/")), (char) =>
        char.charCodeAt(0),
      ),
    );
  } catch {
    throw new Error("The return link could not be read. Import the report JSON instead.");
  }
}

export function exercisePassed(report: ParticipantReport | null): boolean {
  return Boolean(
    report && report.suites.length === 2 && report.suites.every((suite) => suite.passed),
  );
}
