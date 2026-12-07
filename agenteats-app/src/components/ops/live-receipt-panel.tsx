import { useId, type CSSProperties } from "react";
import { CircleAlert } from "lucide-react";
import {
  LIVE_RECEIPT_LIMIT,
  earlierRunNote,
  failedChecks,
  freezeStatus,
  receiptOutcomes,
  type LiveReceipt,
} from "@/lib/workshop/live-receipt";
import { TONE, toneText } from "@/lib/status-tone";
import type { useLiveReceipt } from "@/lib/workshop/use-live-receipt";
import { notProvenNextAction } from "@/lib/workshop/workspace-files";
import { groupCounts, outcomeDrawing } from "@/lib/workshop/receipt-drawing";
import { ACTION, CARD_SECTION } from "./control-styles";
import { CountBars } from "./count-bars";
import { ReceiptCheckName } from "./receipt-check-name";
import { LoaderNote, RichText } from "./workspace-loader";
import { formatMoment } from "@/lib/workshop/moment";

/** What Finish's receipt reading said, which appears by itself: the page reads the workspace
 * receipt when Finish settles and on arrival. Its polite status stays in the accessibility tree
 * while empty, so a result is announced when it appears, and a file import's notice is announced
 * too. */
export function ReceiptStatus({ state }: { state: ReturnType<typeof useLiveReceipt> }) {
  return (
    <div id="live-receipt-import" className="scroll-mt-24">
      <div role="status" className="text-sm [&:not(:empty)]:mt-3">
        {state.loaded ? <LoaderNote message={state.loaded} /> : null}
      </div>
      {state.notice && (
        <p role="status" className="mt-3 text-sm text-ink-2">
          {state.notice}
        </p>
      )}
      {state.error && (
        <p role="alert" className={`mt-3 text-sm ${TONE.fail.text}`}>
          {state.error}
          {state.receipt ? " The displayed receipt stays unchanged." : ""}
        </p>
      )}
    </div>
  );
}

/** The fallback for a receipt that was downloaded: the file import, with its validation, folded
 * in Operate's Go deeper. */
export function ReceiptFileImport({ state }: { state: ReturnType<typeof useLiveReceipt> }) {
  return (
    <section aria-label="Working from a downloaded file?" data-receipt-file-import>
      <h4 className="text-sm font-semibold">Working from a downloaded file?</h4>
      <p className="mt-1 max-w-[65ch] text-sm leading-relaxed text-ink-2">
        Finish&apos;s receipt appears in its card by itself, and only the receipt of your current
        run counts. If you saved <code>live-receipt.json</code> from this run, choose it here. It
        goes through the same checks and stays in this browser.
      </p>
      <label className="mt-2 block text-sm font-semibold">
        Import your live recovery receipt
        <input
          type="file"
          accept=".json,application/json"
          className="mt-2 block w-full min-w-0 text-sm file:mr-3 file:min-h-11"
          onChange={async (event) => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            if (!file) return;
            try {
              if (file.size > LIVE_RECEIPT_LIMIT)
                throw new Error("Choose a live receipt smaller than 64 KB.");
              state.accept(await file.text());
            } catch (cause) {
              state.setError(
                cause instanceof Error ? cause.message : "The receipt could not be read.",
              );
            }
          }}
        />
      </label>
    </section>
  );
}

function Verdict({ passed, children }: { passed: boolean; children: string }) {
  return <strong className={`shrink-0 ${toneText(passed ? "PASS" : "FAIL")}`}>{children}</strong>;
}

const OUTCOME_TEXT = { PASS: "PASS", FAIL: "FAIL", NOT_IN_RECEIPT: "Not in this receipt" };

/** The lab's customer outcomes, each from the receipt check that proves it, drawn from the
 * check's counts where the receipt carries them. */
function Outcomes({ receipt }: { receipt: LiveReceipt }) {
  const rows = receiptOutcomes(receipt);
  if (!rows.length) return null;
  const drawingFor = (outcome: string) => outcomeDrawing(receipt, outcome);
  return (
    <>
      <h4 className="mt-5 text-sm font-semibold">Customer outcomes in this receipt</h4>
      <dl
        className="mt-2 divide-y divide-line text-sm"
        aria-label="Customer outcomes in this receipt"
      >
        {rows.map((row) => (
          <div
            key={row.id}
            data-receipt-outcome={row.id}
            className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-3 py-2"
          >
            <dt className="min-w-0">
              {row.label}
              {drawingFor(row.id) ? (
                <CountBars drawing={drawingFor(row.id)!} drawn="outcome" />
              ) : row.detail ? (
                <span data-outcome-detail className="mt-1 block break-words text-ink-2">
                  {row.detail}
                </span>
              ) : null}
              <ReceiptCheckName
                lab={receipt.scenario}
                id={row.check}
                className="mt-1 block text-xs text-ink-2"
                plain
              />
            </dt>
            <dd
              className={`shrink-0 rounded-md px-2 py-1 font-semibold ${toneText(row.status)} ${TONE[row.status === "PASS" ? "proven" : row.status === "FAIL" ? "fail" : "neutral"].wash}`}
            >
              {OUTCOME_TEXT[row.status]}
            </dd>
          </div>
        ))}
      </dl>
    </>
  );
}

/** Each policy decision the receipt records. A DENIED row is the policy refusing a control,
 * which for a protected owner, such as Friday's settlement, is the result the lab expects. */
function Authorizations({ rows }: { rows: LiveReceipt["authorizations"] }) {
  if (!rows.length)
    return (
      <p className="mt-2 text-sm text-ink-2">No policy-authorized control ran in this receipt.</p>
    );
  return (
    <>
      <div
        className="mt-2 relative overflow-x-auto"
        role="region"
        aria-label="Authorization decisions"
        tabIndex={0}
      >
        <AuthorizationTable rows={rows} />
      </div>
      {rows.some((row) => row.decision === "DENIED") ? (
        <p data-denied-note className="mt-2 text-sm text-ink-2">
          DENIED by Cedar policy means AgentCore Policy refused the control; DENIED by the executor
          means Policy allowed it, but the executor's own check of the registry or the live session
          failed. Either way nothing ran. For a protected owner, a refusal is the expected result.
        </p>
      ) : null}
    </>
  );
}

function AuthorizationTable({ rows }: { rows: LiveReceipt["authorizations"] }) {
  return (
    <table className="w-full text-left text-sm">
      <thead>
        <tr className="border-b border-line-strong">
          <th scope="col" className="py-2 pr-3">
            Control
          </th>
          <th scope="col" className="py-2 pr-3">
            Owner
          </th>
          <th scope="col" className="py-2 pr-3">
            Decision
          </th>
          <th scope="col" className="py-2">
            Used
          </th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row, index) => (
          <tr key={`${row.tool}-${index}`} className="border-b border-line last:border-0">
            <td className="break-words py-2 pr-3 font-mono text-xs">{row.tool}</td>
            <td className="break-words py-2 pr-3 font-mono text-xs">{row.owner}</td>
            <td className="py-2 pr-3 font-semibold">
              {row.decision.replaceAll("_", " ")}
              {row.refused_by ? (
                <span data-refused-by={row.refused_by} className="font-normal text-ink-2">
                  {row.refused_by === "policy" ? " by Cedar policy" : " by the executor"}
                </span>
              ) : null}
            </td>
            <td className="py-2">{row.consumed ? "Yes" : "No"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const FREEZE_TEXT = { PASS: "Yes", FAIL: "No", NOT_IN_RECEIPT: "Not in this receipt" };

/** The `evaluator_matches_freeze` check: your current freeze's hash, and a passing run of its new
 * cases under that freeze. */
function FreezeRow({ receipt }: { receipt: LiveReceipt }) {
  const status = freezeStatus(receipt);
  return (
    <div className="flex flex-wrap justify-between gap-3 py-2">
      <dt>evaluator.py is the one you froze and passed its new cases with</dt>
      <dd className={`shrink-0 font-semibold ${toneText(status)}`}>{FREEZE_TEXT[status]}</dd>
    </div>
  );
}

/** A NOT PROVEN receipt of the current run: each failed check by name with the receipt's
 * own message, then the one next action. */
export function RecoveryNotProven({ receipt }: { receipt: LiveReceipt }) {
  const headingId = useId();
  return (
    <section
      aria-labelledby={headingId}
      data-recovery-not-proven={receipt.run_id}
      className={`mt-6 rounded-xl ${TONE.fail.wash} p-6 sm:p-8`}
    >
      <h3
        id={headingId}
        className={`flex items-center gap-2 text-xl font-semibold ${TONE.fail.text}`}
      >
        <CircleAlert size={20} aria-hidden="true" className="shrink-0" />
        Recovery not proven
      </h3>
      <p className="mt-2 break-words text-sm text-ink-2">
        Run <code className="break-words">{receipt.run_id}</code> finished, and its receipt does not
        prove recovery. What failed:
      </p>
      <ul className="mt-3 space-y-2 text-sm" aria-label="Failed checks">
        {failedChecks(receipt).map((check) => (
          <li key={check.name} className="break-words">
            {check.label ? (
              <>
                <strong>{check.label}</strong>{" "}
                <code className="break-words font-mono text-xs font-normal text-ink-2">
                  {check.name}
                </code>
              </>
            ) : (
              <code className="break-words font-semibold">{check.name}</code>
            )}
            : {check.message}
          </li>
        ))}
      </ul>
      <p data-next-action className="mt-4 break-words text-sm font-semibold">
        <RichText message={{ tone: "warning", text: notProvenNextAction(), rich: true }} />
      </p>
    </section>
  );
}

/** The participant's own receipt. Separate from, and never shown as, the recorded reference.
 * The loader and the file import announce each receipt; this panel only shows it. */
export function LiveReceiptPanel({
  receipt,
  earlierRun = false,
  unconfirmed = false,
  onRemove,
}: {
  receipt: LiveReceipt | null;
  /** True when the workspace names another run as current: the receipt is not used. */
  earlierRun?: boolean;
  /** True when the page could not confirm the receipt's run as current: it is not used. */
  unconfirmed?: boolean;
  onRemove: () => void;
}) {
  const gate = receipt?.participant_gate;
  const verdict = unconfirmed
    ? "Run not confirmed"
    : earlierRun
      ? "Earlier run"
      : receipt?.recovered
        ? "Recovered"
        : "Not proven";
  return (
    <section aria-labelledby="live-receipt-heading" className={`mt-4 ${CARD_SECTION}`}>
      <h3 id="live-receipt-heading" className="text-base font-semibold">
        Your live recovery receipt
      </h3>
      {!receipt || !gate ? (
        <p className="mt-2 text-sm text-ink-2">
          No live receipt yet. Customer recovery stays unproven until Finish and reconcile writes
          one.
        </p>
      ) : (
        <>
          <p
            data-receipt-verdict
            className={`mt-3 rounded-lg px-4 py-3 text-xl font-semibold ${toneText(verdict)} ${TONE[unconfirmed || earlierRun ? "warn" : receipt.recovered ? "proven" : "fail"].wash}`}
          >
            {verdict}
          </p>
          {unconfirmed && (
            <p data-unconfirmed-run className="mt-1 break-words text-sm text-ink-2">
              This page could not confirm that {receipt.run_id} is your current run, so this receipt
              is not used. It is read again when you return to this tab or finish again.
            </p>
          )}
          {earlierRun && (
            <p
              data-earlier-run
              className={`mt-1 break-words text-sm font-semibold ${TONE.warn.text}`}
            >
              {earlierRunNote(receipt)}
            </p>
          )}
          <p className="mt-1 break-words text-sm text-ink-2">
            Finished <time dateTime={receipt.finished_at}>{formatMoment(receipt.finished_at)}</time>
            . Run <code className="break-words">{receipt.run_id}</code>, source{" "}
            <code>{receipt.source_revision.slice(0, 12)}</code>.
          </p>
          <Outcomes receipt={receipt} />
          <details
            data-mechanical-checks
            className="mt-4 border-t border-line"
            open={receipt.mechanical.checks.some((check) => !check.passed) || undefined}
          >
            <summary className="min-h-11 cursor-pointer py-3 text-sm font-semibold">
              Receipt checks: {receipt.mechanical.checks.filter((check) => check.passed).length} of{" "}
              {receipt.mechanical.checks.length} passed
            </summary>
            <p className="mb-3 max-w-[65ch] text-sm text-ink-2" data-gate-rule>
              Every check must pass: one FAIL makes the receipt NOT PROVEN, however many others
              pass. Nothing is averaged.
            </p>
            <ol className="gate-checklist mb-2 space-y-1" aria-label="Receipt checks">
              {receipt.mechanical.checks.map((check, index) => (
                <li
                  key={check.id}
                  className={`rounded-md px-3 py-2 text-sm ${check.passed ? "" : TONE.fail.wash}`}
                  style={{ "--gate-row": index } as CSSProperties}
                  data-gate={check.passed ? "pass" : "fail"}
                >
                  <div className="flex items-start justify-between gap-3">
                    <ReceiptCheckName lab={receipt.scenario} id={check.id} />
                    <Verdict passed={check.passed}>{check.passed ? "PASS" : "FAIL"}</Verdict>
                  </div>
                  {check.detail && (
                    <p className="mt-1 break-words text-ink-2">{groupCounts(check.detail)}</p>
                  )}
                </li>
              ))}
            </ol>
          </details>
          <dl className="mt-5 divide-y divide-line text-sm">
            <div className="flex flex-wrap justify-between gap-3 py-2">
              <dt>Your recovery check</dt>
              <dd className="min-w-0 break-words">
                <Verdict passed={gate.passed}>
                  {gate.passed
                    ? "PASS"
                    : `FAIL (${gate.error ?? "your check returned not recovered"})`}
                </Verdict>
              </dd>
            </div>
            <div className="flex flex-wrap justify-between gap-3 py-2">
              <dt>evaluator.py unchanged while it ran</dt>
              <dd>
                <Verdict passed={gate.unchanged}>{gate.unchanged ? "Yes" : "No"}</Verdict>
              </dd>
            </div>
            <FreezeRow receipt={receipt} />
          </dl>
          <h4 className="mt-5 text-sm font-semibold">Authorization decisions</h4>
          <Authorizations rows={receipt.authorizations} />
          <p className="mt-4 break-words text-sm leading-relaxed">{receipt.scope}</p>
          <p className="mt-3 text-xs text-ink-2">
            From your workspace or an imported file. AgentEats checks its shape, consistency and
            leaks. It cannot re-run your checks or replace the recorded reference run.
          </p>
          <button type="button" className={`${ACTION} mt-4`} onClick={onRemove}>
            Remove this receipt
          </button>
          <p className="mt-2 text-xs text-ink-2">
            Removing it lets you import any receipt for this lab, including an earlier run.
          </p>
        </>
      )}
    </section>
  );
}
