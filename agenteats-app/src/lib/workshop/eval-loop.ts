import { z } from "zod";
import { midweekEvalSchema } from "./midweek-eval";
import type { WeekId } from "./week";

export const EVAL_LESSON: Record<WeekId, { criterion: string; lesson: string }> = {
  midweek: {
    criterion: "recovery_standard",
    lesson: "Calibrate your grader against exact identities, not matching counts.",
  },
  friday: {
    criterion: "authorization",
    lesson: "A correct diagnosis does not grant permission to interrupt the owner.",
  },
  superbowl: {
    criterion: "procedure",
    lesson: "Repair order matters. Each independent mechanism needs its own proof.",
  },
};
const records = midweekEvalSchema.shape.records.shape;
const comparison = records.compare.unwrap();
const calibration = records.calibrate.unwrap();
const evidence = z.record(z.string(), z.unknown());
const sharedSchema = midweekEvalSchema.extend({
  schema_version: z.literal("skill-eval-v3"),
  scenario: z.enum(["midweek", "friday", "superbowl"]),
  lesson: z.string().max(1000),
  grader_stale: z.boolean().optional(),
  /** The freeze itself no longer matches what it binds; `stale` alone can mean only a later
   * record (compare, decide) was made under an earlier freeze. */
  freeze_stale: z.boolean().optional(),
  /** False when the newest live capture belongs to an earlier run than the lab's current one;
   * the host computes it on every read, because a new run writes no learning record. */
  capture_current: z.boolean().optional(),
  /** The four calibration examples as evidence alone, keyed as the labels file is: never a
   * reviewed reference or a reason (`eval_loop.EvalLoop.examples`). */
  examples: z
    .array(z.strictObject({ key: z.string().regex(/^[a-z][a-z0-9_]{0,63}$/), evidence }))
    .length(4)
    .optional(),
  records: midweekEvalSchema.shape.records.extend({
    calibrate: calibration
      .extend({
        /** The SHA-256 of each grader file the check read, as `loop calibrate` recorded them. */
        artifacts: z.record(z.string(), z.string().nullable()).optional(),
        rows: z
          .array(calibration.shape.rows.element.extend({ evidence: evidence.optional() }))
          .max(20),
      })
      .optional(),
    freeze: z
      .object({
        file: z.string().regex(/^eval-freeze-[a-f0-9]{12}\.json$/),
        created_at: z.string(),
        criterion: z.string().max(100),
        /** The two authored files exactly as frozen: the participant's own rubric line. */
        authored: z
          .object({
            "expected-behavior.json": z.string().max(32_000),
            "rubric.json": z.string().max(32_000),
          })
          .optional(),
      })
      .optional(),
    compare: comparison
      .extend({
        new_agent_run: z.literal(true),
        comparison_id: z.uuid(),
        live_run_id: z.string().max(100),
        rows: z
          .array(
            comparison.shape.rows.element.extend({
              answer: z.string().max(100_000),
              model_grade: z.enum(["PASS", "PARTIAL", "FAIL", "DISPUTED", "NOT_ASSESSABLE"]),
            }),
          )
          .length(2),
      })
      .optional(),
  }),
});
export type EvalLearningRecord = z.infer<typeof sharedSchema>;
export type LearningExample = NonNullable<EvalLearningRecord["examples"]>[number];
export type CalibrationRow = NonNullable<
  EvalLearningRecord["records"]["calibrate"]
>["rows"][number];
export function parseEvalLearning(value: unknown, lab: WeekId): EvalLearningRecord {
  const report = sharedSchema.parse(value);
  if (report.scenario !== lab) throw new Error("Choose this lab's learning record.");
  return report;
}
