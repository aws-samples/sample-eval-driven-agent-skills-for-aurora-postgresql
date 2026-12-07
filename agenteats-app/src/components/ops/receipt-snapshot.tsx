import { Check, Download, RefreshCw } from "lucide-react";
import { FastTrackedNote } from "./fast-track";
import { TONE, toneOf, toneText, type Tone } from "@/lib/status-tone";
import { WarnMark } from "@/components/warn-mark";
import { downloadJson } from "@/lib/browser-files";
import { labResults } from "@/lib/workshop/lab-reports";
import { receiptOutcomes, type LiveReceipt } from "@/lib/workshop/live-receipt";
import type { useLabReports } from "@/lib/workshop/use-lab-reports";
import { useWeekRecap } from "@/lib/workshop/use-week-recap";
import { groupCounts, outcomeDrawing } from "@/lib/workshop/receipt-drawing";
import type { useLiveReceipt } from "@/lib/workshop/use-live-receipt";
import type { RunEvidence as ObservedRun } from "@/lib/workshop/map-observed";
import type { useWeek } from "@/lib/workshop/use-week";
import {
  OUTCOMES,
  WEEK,
  outcomeLabel,
  type RecordedRun,
  type WeekEntry,
  type WeekId,
} from "@/lib/workshop/week";
import { cn } from "@/lib/utils";
import { ACTION, CARD_SECTION, PANEL_HEAD, PANEL_TOP } from "./control-styles";
import { CountBars } from "./count-bars";
import { NowGoal } from "./now-goal";
import { ReceiptCheckName } from "./receipt-check-name";
import { WeekRecapCard } from "./week-recap";
import { formatMoment } from "@/lib/workshop/moment";

type ReceiptState = ReturnType<typeof useLiveReceipt>;
type Evidence = ReturnType<typeof useWeek>;
type RecordedEntry = Extract<WeekEntry, { state: "recorded" }>;

function StateLabel({
  entry,
  unavailable,
  loading,
}: {
  entry?: WeekEntry;
  unavailable?: boolean;
  loading?: boolean;
}) {
  const verified =
    entry?.state === "recorded" &&
    entry.evidence_kind === "live" &&
    entry.business_outcome === "VERIFIED";
  const label = loading
    ? "Reading evidence..."
    : unavailable
      ? "Evidence unavailable"
      : outcomeLabel(entry);
  return (
    <span className={`inline-flex items-center gap-2 text-sm font-semibold ${toneText(label)}`}>
      {verified && !unavailable && <Check aria-hidden="true" size={16} />}
      {label}
    </span>
  );
}

function downloadReceipt(run: RecordedRun) {
  downloadJson(`${run.run_id}-summary.json`, run);
}

/** The maintainers' recorded reference run, folded under the snapshot: never the
 * participant's own receipt, and never merged with it. Drawn only for a run that was published. */
function RunEvidence({
  run,
  loading,
  refresh,
}: {
  run: RecordedEntry;
  loading: boolean;
  refresh: () => void;
}) {
  return (
    <section aria-labelledby="recorded-heading" className={`mt-3 ${CARD_SECTION}`}>
      <p className="mb-3 text-sm text-ink-2">
        A run the workshop team recorded. It is separate from your own run.
      </p>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h3 id="recorded-heading" className="text-base font-semibold">
          Recorded result
        </h3>
        <button
          type="button"
          className={`${ACTION} px-3`}
          disabled={loading}
          onClick={refresh}
          aria-label="Refresh recorded evidence"
        >
          <RefreshCw aria-hidden="true" size={16} />
        </button>
      </div>
      <div className="mt-4" aria-live="polite">
        <StateLabel entry={run} loading={loading} />
      </div>
      <>
        {run.evidence_kind === "fixture" && (
          <p
            className={`mt-3 flex items-start gap-2.5 rounded-sm ${TONE.warn.panel} p-3 text-sm font-semibold ${TONE.warn.text}`}
          >
            <WarnMark />
            Test fixture. These results do not establish live recovery.
          </p>
        )}
        <p className="mt-3 text-sm text-ink-2">
          Recorded <time dateTime={run.completed_at}>{formatMoment(run.completed_at)}</time>. This
          is a completed run, not current telemetry.
        </p>
        <dl className="mt-5 divide-y divide-line">
          {[
            ["Decision", run.decision],
            ["Execution", run.execution],
            ["Business proof", run.business_outcome],
          ].map(([label, value]) => (
            <div key={label} className="flex flex-wrap justify-between gap-2 py-3 text-sm">
              <dt className="text-ink-2">{label}</dt>
              <dd className="font-semibold">{value.replaceAll("_", " ")}</dd>
            </div>
          ))}
        </dl>
        <ul className="mt-4 space-y-4" aria-label="Independent business checks">
          {run.checks.map((check) => (
            <li key={check.id}>
              <div className="flex items-start justify-between gap-3 text-sm">
                <span className="font-semibold">{check.label}</span>
                <span className={`shrink-0 ${toneText(check.status)}`}>
                  {check.status.replaceAll("_", " ")}
                </span>
              </div>
              <p className="mt-1 text-sm leading-relaxed text-ink-2">{check.detail}</p>
            </li>
          ))}
        </ul>
        <details className="mt-6 border-t border-line pt-4">
          <summary className="min-h-11 cursor-pointer py-2 text-sm font-semibold">
            Run identity and export
          </summary>
          <dl className="mt-3 space-y-3 text-sm">
            <div>
              <dt className="text-ink-2">Run</dt>
              <dd className="mt-1 break-all font-mono text-xs">{run.run_id}</dd>
            </div>
            <div>
              <dt className="text-ink-2">Source commit</dt>
              <dd className="mt-1 break-all font-mono text-xs">{run.source_sha}</dd>
            </div>
          </dl>
          <button type="button" className={`${ACTION} mt-4`} onClick={() => downloadReceipt(run)}>
            <Download aria-hidden="true" size={16} />
            Download summary
          </button>
        </details>
      </>
    </section>
  );
}

/** One outcome as the participant's own receipt shows it: only the receipt confirmed as the
 * current run's counts, and one of an earlier run, or of a run the page could not confirm,
 * says so. */
function receiptCell(receipt: ReceiptState, key: string): string {
  if (!receipt.receipt) return "No receipt yet";
  if (receipt.earlier) return "Earlier run (not used)";
  if (receipt.unconfirmed) return "Run not confirmed";
  if (!receipt.confirmed) return "Checking your current run";
  const row = receiptOutcomes(receipt.confirmed).find((outcome) => outcome.id === key);
  if (!row || row.status === "NOT_IN_RECEIPT") return "Not in this receipt";
  return row.status;
}

function referenceCell(entry: WeekEntry | undefined, observed: RecordedRun | null, key: string) {
  const check = observed?.checks.find((c) => c.id === key);
  if (check?.status === "PASS") return "Verified in reference";
  if (check?.status === "FAIL") return "Not recovered";
  if (entry?.state === "recorded" && entry.evidence_kind === "fixture") return "Test fixture only";
  return "Not yet proved";
}

/** What the receipt as a whole says, as the title row's pill. */
function receiptPill(receipt: ReceiptState): { tone: Tone; text: string } {
  if (!receipt.receipt) return { tone: "neutral", text: "No receipt yet" };
  if (receipt.earlier) return { tone: "warn", text: "Earlier run, not used" };
  if (receipt.unconfirmed) return { tone: "warn", text: "Run not confirmed" };
  if (!receipt.confirmed) return { tone: "neutral", text: "Checking your current run" };
  const checks = receipt.confirmed.mechanical.checks;
  const passed = checks.filter((check) => check.passed).length;
  return receipt.confirmed.recovered
    ? { tone: "proven", text: `RECOVERED, ${passed} of ${checks.length} checks` }
    : { tone: "fail", text: `NOT PROVEN, ${passed} of ${checks.length} checks` };
}

/** Each outcome the customer needs, with the participant's own receipt first and the
 * maintainers' recorded reference beside it, never merged. A confirmed receipt draws its
 * counts under the outcome. */
function CustomerOutcomes({
  id,
  evidence,
  receipt,
}: {
  id: WeekId;
  evidence: Evidence;
  receipt: ReceiptState;
}) {
  const entry = evidence.entry(id);
  const observed =
    evidence.result?.state === "ok" && entry?.state === "recorded" && entry.evidence_kind === "live"
      ? entry
      : null;
  const outcomes = receipt.confirmed ? receiptOutcomes(receipt.confirmed) : [];
  return (
    <div className="flex flex-col gap-2">
      <div
        className="relative overflow-x-auto rounded-card border border-line bg-raised"
        role="region"
        aria-label="Customer before and after"
        tabIndex={0}
      >
        <table className="w-full table-fixed text-left text-sm">
          <thead>
            <tr className="border-b border-line text-xs text-ink-3">
              <th scope="col" className="px-4 py-2.5 font-semibold">
                Required after
              </th>
              <th scope="col" className="w-[38%] px-4 py-2.5 font-semibold">
                Your receipt
              </th>
              {observed ? (
                <th scope="col" className="w-[24%] px-4 py-2.5 font-semibold">
                  Recorded reference
                </th>
              ) : null}
            </tr>
          </thead>
          <tbody>
            {OUTCOMES[id].map(([key, before, after]) => {
              const mine = receiptCell(receipt, key);
              const row = outcomes.find((outcome) => outcome.id === key);
              const drawing = receipt.confirmed ? outcomeDrawing(receipt.confirmed, key) : null;
              const proof = referenceCell(entry, observed, key);
              return (
                <tr
                  key={key}
                  data-outcome={key}
                  className="border-b border-line align-top last:border-0"
                >
                  <th scope="row" className="px-4 py-3 font-semibold">
                    <span className="block">{after}</span>
                    <span className="mt-0.5 block text-xs font-normal text-ink-2">
                      Before: {before}
                    </span>
                    {drawing ? (
                      <div className="font-normal">
                        <CountBars drawing={drawing} drawn="outcome" />
                      </div>
                    ) : null}
                  </th>
                  <td data-your-receipt className="px-4 py-3">
                    <span
                      data-receipt-status
                      className={cn(
                        "inline-flex rounded-xs px-2 py-0.5 text-xs font-semibold",
                        TONE[toneOf(mine)].text,
                        TONE[toneOf(mine)].wash,
                      )}
                    >
                      {mine}
                    </span>
                    {row?.detail ? (
                      <span
                        data-outcome-detail
                        className="mt-1.5 block break-words text-xs text-ink-2"
                      >
                        {row.detail}
                      </span>
                    ) : null}
                  </td>
                  {observed ? (
                    <td className={`px-4 py-3 text-xs font-semibold ${toneText(proof)}`}>
                      {proof}
                    </td>
                  ) : null}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {receipt.unconfirmed ? (
        <p data-unconfirmed-run className="break-words text-sm text-ink-2">
          Your receipt {receipt.unconfirmed.run_id} is not used here: this page could not confirm
          that it is your current run.
        </p>
      ) : null}
    </div>
  );
}

/** The maintainers' recorded reference, said in one line and folded: it never ran the
 * participant's skill or recovery check. Nothing is drawn until a reference run is published, so
 * the participant is never offered an empty panel beside their own receipt. */
function Reference({ id, evidence }: { id: WeekId; evidence: Evidence }) {
  const entry = evidence.entry(id);
  if (evidence.result?.state !== "ok" || entry?.state !== "recorded") return null;
  return (
    <div id="reference">
      <p className="text-xs text-ink-2">
        {`Reference run recorded ${formatMoment(entry.completed_at)}. It did not run your skill or recovery check.`}
      </p>
      <details>
        <summary className="min-h-11 cursor-pointer py-2 text-sm font-semibold">
          Compare with a reference run
        </summary>
        <RunEvidence run={entry} loading={evidence.loading} refresh={evidence.refresh} />
      </details>
    </div>
  );
}

/** Every check of the confirmed receipt, each with its result: one FAIL makes it NOT PROVEN. The
 * headline and the rule stay in view; the tiles, with each check's raw name, are one disclosure
 * that is closed when every check passed and open, failed checks first, when any failed. */
function ReceiptChecks({ receipt }: { receipt: NonNullable<ReceiptState["confirmed"]> }) {
  const checks = receipt.mechanical.checks;
  const failed = checks.filter((check) => !check.passed);
  const shown = [...failed, ...checks.filter((check) => check.passed)];
  return (
    <section aria-labelledby="snapshot-checks-heading" data-snapshot-checks>
      <h3 id="snapshot-checks-heading" className="text-sm font-semibold">
        Every check: {checks.length - failed.length} of {checks.length} passed
      </h3>
      <p className="mt-0.5 text-sm text-ink-2">
        One FAIL makes the receipt NOT PROVEN, however many others pass. Nothing is averaged.
      </p>
      <details
        key={`${receipt.run_id}-${failed.length}`}
        data-snapshot-checks-fold
        open={failed.length > 0}
      >
        <summary className="min-h-11 cursor-pointer py-3 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus">
          Show each check
        </summary>
        <ol className="grid gap-1.5 sm:grid-cols-2">
          {shown.map((check) => (
            <li
              key={check.id}
              data-snapshot-check={check.passed ? "pass" : "fail"}
              title={check.detail ? groupCounts(check.detail) : undefined}
              className={cn(
                "flex min-w-0 items-center justify-between gap-3 rounded-sm px-3 py-2 text-xs",
                check.passed ? "bg-raised ring-1 ring-line" : TONE.fail.wash,
              )}
            >
              <ReceiptCheckName lab={receipt.scenario} id={check.id} />
              <strong className={check.passed ? TONE.proven.text : TONE.fail.text}>
                {check.passed ? "PASS" : "FAIL"}
              </strong>
            </li>
          ))}
        </ol>
      </details>
    </section>
  );
}

/** This lab so far, read each time Return to customer opens: its own row of the week, this lab's
 * customer only, with its receipt and report as this page already holds them. Without the
 * workspace loaders there is nothing to read. */
function LabSoFar({
  id,
  open,
  enabled,
  confirmed,
  reportState,
}: {
  id: WeekId;
  open: boolean;
  enabled: boolean;
  confirmed: LiveReceipt | null;
  reportState: ReturnType<typeof useLabReports>;
}) {
  const results = labResults(reportState.reports, reportState.currentEvaluator);
  const recap = useWeekRecap({
    enabled,
    active: open,
    own: {
      lab: id,
      receipt: confirmed,
      report: results.exercise,
      earlier: results.earlierEvaluator,
    },
  });
  if (recap.state === "off") return null;
  if (recap.state === "reading")
    return (
      <p data-week-recap="reading" className="text-sm text-ink-2">
        Reading your week…
      </p>
    );
  return <WeekRecapCard rows={recap.rows} level={2} where="return" only={id} />;
}

/** Return to customer's left panel, before the map: where the customer is now and the goal, this
 * lab so far, then the participant's own receipt as one snapshot, every customer outcome and every check, with the recorded reference
 * folded under it. Only the receipt confirmed as the current run's counts; nothing else is drawn
 * as passed. */
export function ReceiptSnapshot({
  id,
  open,
  evidence,
  receiptState,
  reportState,
  loaders,
  observed,
}: {
  id: WeekId;
  /** Whether Return to customer is open, which reads the lab so far again. */
  open: boolean;
  /** What the current run observed, for Now. */
  observed: ObservedRun;
  evidence: Evidence;
  receiptState: ReceiptState;
  reportState: ReturnType<typeof useLabReports>;
  /** Whether this deployment offers the workspace loaders the lab so far reads through. */
  loaders: boolean;
}) {
  const pill = receiptPill(receiptState);
  const confirmed = receiptState.confirmed;
  return (
    <div data-receipt-snapshot className="flex shrink-0 flex-col gap-3">
      {/* The panel's title row, level with the task's heading, and as deep as its row, so Now and
          the Answer card start level. */}
      <div className={PANEL_TOP}>
        <h2 className="text-base font-semibold">
          {WEEK.find((item) => item.id === id)?.title} so far
        </h2>
      </div>
      <NowGoal
        lab={id}
        evidence={observed}
        earlier={receiptState.earlier}
        unconfirmed={receiptState.unconfirmed?.run_id ?? null}
        chat="return"
      />
      <LabSoFar
        id={id}
        open={open}
        enabled={loaders}
        confirmed={confirmed}
        reportState={reportState}
      />
      <FastTrackedNote />
      <section aria-labelledby="snapshot-heading" className="flex flex-col gap-3">
        <div className={PANEL_HEAD}>
          <h2 id="snapshot-heading" className="text-base font-semibold">
            Your recovery receipt
          </h2>
          <span
            data-receipt-pill={pill.tone}
            className={cn(
              "inline-flex items-center gap-2 rounded-pill px-3 py-1 text-sm font-semibold",
              TONE[pill.tone].wash,
              TONE[pill.tone].text,
            )}
          >
            <span aria-hidden="true" className={cn("size-2 rounded-full", TONE[pill.tone].mark)} />
            {pill.text}
          </span>
        </div>
        {confirmed ? (
          <p className="-mt-2 break-words text-xs text-ink-2">
            Finished{" "}
            <time dateTime={confirmed.finished_at}>{formatMoment(confirmed.finished_at)}</time>. Run{" "}
            <code className="break-all">{confirmed.run_id}</code>.
          </p>
        ) : (
          <p className="-mt-2 text-xs text-ink-2">
            Finish and reconcile, in 5 Operate, writes it. Until then nothing here is proven.
          </p>
        )}
        <CustomerOutcomes id={id} evidence={evidence} receipt={receiptState} />
        {confirmed ? <ReceiptChecks receipt={confirmed} /> : null}
        <Reference id={id} evidence={evidence} />
      </section>
    </div>
  );
}
