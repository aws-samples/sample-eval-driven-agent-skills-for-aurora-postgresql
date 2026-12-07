import { z } from "zod";

const text = z.string().max(30_000);
const record = z.object({ file: text, created_at: text });
const dataset = z.object({ id: text, role: text, kind: text, source: text, stakes: text });
export const midweekEvalSchema = z.object({
  schema_version: z.literal("midweek-eval-v1"),
  created_at: text,
  stale: z.boolean(),
  boundary: text,
  takeaway: z.object({ filename: text, markdown: text }).optional(),
  reset: z
    .object({ state: z.enum(["NOT_NEEDED", "STOPPED", "NOT_CONFIRMED"]), reason: text })
    .optional(),
  dataset: z.array(dataset).max(10).optional(),
  records: z.object({
    capture: record
      .extend({
        capture_status: z.enum(["CAPTURED", "RECORDED_FALLBACK"]),
        stakes: text,
        source: text,
        evidence_captured: text.nullable(),
        live_capture_passed: z.boolean(),
      })
      .refine(
        (capture) => capture.live_capture_passed === (capture.capture_status === "CAPTURED"),
        {
          message: "Recorded fallback cannot establish live capture",
        },
      )
      .optional(),
    calibrate: record
      .extend({
        passed: z.boolean(),
        labels_complete: z.boolean(),
        counts: z.object({
          examples: z.number().int(),
          agreed: z.number().int(),
          false_passes: z.number().int(),
          false_failures: z.number().int(),
          grader_errors: z.number().int(),
          participant_disagreements: z.number().int(),
        }),
        rows: z
          .array(
            z.object({
              id: text,
              participant: z.boolean().nullable(),
              reviewed_reference: z.boolean(),
              grader: z.boolean().nullable(),
              agrees: z.boolean(),
              reason: text,
            }),
          )
          .max(20),
      })
      .optional(),
    freeze: record.optional(),
    compare: record
      .extend({
        regression: z.boolean(),
        new_agent_run: z.literal(false),
        skill_effect_demonstrated: z.literal(false),
        boundary: text,
        rows: z
          .array(
            z.object({
              arm: z.enum(["baseline", "skill"]),
              attempt: text,
              criterion: text,
              grader_type: z.enum(["human", "model judge"]),
              provider: text,
              grade: z.enum([
                "PASS",
                "PARTIAL",
                "FAIL",
                "DISPUTED",
                "NOT_ASSESSABLE",
                "NOT_CONFIRMED",
              ]),
              reason: text,
              quote: text,
              answer: text,
              proposed: text,
              executed: text,
              confirmed: text,
              execution_mode: text,
              evidence_captured: text,
            }),
          )
          .length(2),
      })
      .optional(),
    "held-out": record
      .extend({
        passed: z.boolean(),
        scope: text,
        explanation: text,
        agent_evaluated: z.literal(false),
      })
      .optional(),
    decide: record
      .extend({
        choice: text,
        reason: text,
        release: z.literal("NOT_QUALIFIED"),
        release_qualified: z.literal(false),
        recovery: z.literal("Not confirmed"),
        remaining: z.array(text).max(20),
      })
      .optional(),
  }),
});
export type MidweekEval = z.infer<typeof midweekEvalSchema>;
