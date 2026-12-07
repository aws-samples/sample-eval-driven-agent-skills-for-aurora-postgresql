import { z } from "zod";
import { requestWorkshopRelay, type RelayRequestOptions } from "./relay-client";
import type { WeekId } from "./week";

const runId = z.string().regex(/^(midweek|friday|superbowl)-\d{8}T\d{6}Z-[0-9a-f]{8}$/);
const instant = z.iso.datetime({ offset: true });
const count = (most: number) => z.number().int().min(0).max(most);

/** A recorded test order, as `lab_actions.customer_probe` projects it from the run's state. */
export const checkoutSchema = z
  .strictObject({
    run_id: runId,
    order_id: z.string().max(160),
    participant_attempt: z.boolean(),
    outcome: z.enum(["COMMITTED", "ERROR"]),
    database_rows: count(10_000),
    kitchen_tickets: count(10_000).nullable(),
    observed_at: instant,
    sqlstate: z
      .string()
      .regex(/^[A-Z0-9]{5}$/)
      .nullable(),
    incident_phase: z.enum(["before", "during"]).nullable(),
  })
  .refine((probe) => probe.order_id.startsWith(`${probe.run_id}-`));
export type CustomerCheckout = z.infer<typeof checkoutSchema>;

const suiteSchema = z.strictObject({
  passed: z.boolean(),
  cases: count(1000),
  passing: count(1000),
});

/** What the files a command wrote say, as `run_journal.public_record` projects it. */
const summarySchema = z.strictObject({
  practice: suiteSchema.optional(),
  regression: suiteSchema.optional(),
  receipt: z
    .strictObject({ recovered: z.boolean(), checks_passed: count(64), checks_total: count(64) })
    .optional(),
  record: z
    .strictObject({
      kind: z.enum(["capture", "calibrate", "freeze", "compare", "held-out", "decide"]),
      file: z
        .string()
        .regex(/^eval-(capture|calibrate|freeze|compare|held-out|decide)-[0-9a-f]{12}\.json$/),
      passed: z.boolean().nullable(),
    })
    .optional(),
  kit: z
    .string()
    .regex(/^agent-testing-kit-[0-9a-f]{12}\.zip$/)
    .optional(),
  report: z
    .string()
    .regex(/^report-[A-Za-z0-9_.-]{1,64}\.json$/)
    .optional(),
  live: z
    .strictObject({
      run_id: runId.nullable(),
      state: z.enum(["none", "unknown", "finished", "stopped", "expired", "incident", "started"]),
    })
    .optional(),
});

/** One run journal record, exactly as `run_journal.public_record` answers. */
export const journalRecordSchema = z.strictObject({
  name: z
    .string()
    .regex(/^\d{8}T\d{12}Z-(?:[0-9a-f]{12}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.json$/),
  request_id: z.uuid().nullable(),
  argv: z.array(z.string().max(2000)).max(40),
  locked: z.boolean(),
  started_at: instant,
  finished_at: instant,
  exit_code: z.number().int().min(-255).max(255),
  outcome: z.enum(["done", "not_passed", "refused", "failed"]),
  stop: z.string().max(600).nullable(),
  policy_refusal: z.string().max(600).nullable(),
  /** A live command's one-line note, such as the other lab's run a start stopped. */
  note: z.string().max(600).nullable().optional(),
  summary: summarySchema,
  files: z
    .array(
      z.strictObject({
        path: z.string().max(403),
        sha256: z
          .string()
          .regex(/^[0-9a-f]{64}$/)
          .nullable(),
        bytes: z.number().int().min(0),
      }),
    )
    .max(200),
  files_omitted: z.number().int().min(0),
  policy: z
    .array(
      z.strictObject({
        tool: z.string().regex(/^[a-z_]{1,40}$/),
        owner: z.string().regex(/^[a-z_]{1,40}$/),
        authorization_id: z
          .string()
          .regex(/^[A-Za-z0-9_-]{16,64}$/)
          .nullable(),
        decision: z.string().regex(/^[A-Z_]{2,20}$/),
        consumed: z.boolean(),
        /** The layer that denied: Cedar `policy` or the `executor`; absent in older records. */
        refused_by: z.enum(["policy", "executor"]).nullable().optional(),
      }),
    )
    .max(64),
  run_id: runId.nullable(),
});
export type JournalRecord = z.infer<typeof journalRecordSchema>;

/** Every field of a lab action job, as `lab_actions.present` answers. */
export const labJobShape = {
  request_id: z.uuid(),
  action: z.string().regex(/^[a-z][a-z0-9-]{1,63}$/),
  expected_run_id: runId.nullable(),
  status: z.enum(["running", "completed", "refused", "unknown"]),
  message: z.string().max(500),
  checkout: checkoutSchema.nullable(),
  reason: z.string().max(600).nullable(),
  started_at: instant.nullable(),
  finished_at: instant.nullable(),
  result: journalRecordSchema.nullable(),
};
export const labJobSchema = z.strictObject(labJobShape);
export type LabJob = z.infer<typeof labJobSchema>;

/** Posts one registered action with its stable request ID; a lost answer is never retried. */
export async function postLabAction(
  lab: WeekId,
  action: string,
  expectedRun: string | null,
  requestId: string,
  params: Record<string, string> = {},
  { requireIdle, ...options }: RelayRequestOptions & { requireIdle?: boolean } = {},
) {
  return requestWorkshopRelay<unknown>(
    `/agenteats/workspace/${lab}/actions`,
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        action,
        expected_run_id: expectedRun,
        request_id: requestId,
        params,
        ...(requireIdle ? { require_idle: true } : {}),
      }),
    },
    options,
  );
}
