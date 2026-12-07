import { formatMoment } from "@/lib/workshop/moment";
import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowRight, ClipboardCopy } from "lucide-react";
import { useCodeEditorUrl } from "@/lib/workshop/code-editor";
import {
  decodeReportFragment,
  exercisePassed,
  parseParticipantReport,
  REPORT_LIMIT,
  type ParticipantReport,
} from "@/lib/workshop/participant-report";
import { cliLab, type WeekId } from "@/lib/workshop/week";
import { TONE, toneText } from "@/lib/status-tone";
import { ACTION } from "./control-styles";
import { copyToClipboard } from "@/lib/browser-files";

export function EditorHandoff({ id }: { id: WeekId }) {
  const codeEditorUrl = useCodeEditorUrl();
  const [origin, setOrigin] = useState("YOUR_AGENTEATS_URL");
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState(false);
  useEffect(() => setOrigin(window.location.origin), []);
  const command = `.venv/bin/python scripts/workshop.py submit ${cliLab(id)} --app-url '${origin}'`;
  return (
    <div className="mt-5 rounded-card border border-line-strong bg-raised p-5">
      <h3 className="font-semibold">Review SKILL.md, then run the live comparison.</h3>
      <p className="mt-2 text-sm leading-relaxed text-ink-2">
        Edit your scenario skill in Code Editor and upload it below. Compare both answers and their
        supporting observations, then test your recovery check separately.
      </p>
      {codeEditorUrl ? (
        <a className={`${ACTION} mt-4`} href={codeEditorUrl} target="_blank" rel="noreferrer">
          Open Code Editor <ArrowRight size={16} aria-hidden="true" />
        </a>
      ) : (
        <p className="mt-3 text-sm text-ink-2">
          Open <strong>CodeEditorURL</strong> from Workshop Studio Event outputs. Keep AgentEats
          open in this tab.
        </p>
      )}
      <details className="mt-3">
        <summary className="min-h-11 cursor-pointer py-2 text-sm font-semibold text-accent-ink">
          Return your recovery check results
        </summary>
        <p className="mt-2 text-sm text-ink-2">
          Run this in Code Editor&apos;s terminal. Open the printed return link in this browser, or
          download the report JSON from Code Editor and import it below.
        </p>
        <pre className="mt-3 whitespace-pre-wrap break-all rounded-sm bg-tile p-3 text-xs leading-relaxed">
          {command}
        </pre>
        <div className="mt-3 flex flex-wrap gap-3">
          <button
            type="button"
            className={ACTION}
            onClick={async () => {
              const copied = await copyToClipboard(command);
              setCopied(copied);
              setError(!copied);
            }}
          >
            <ClipboardCopy size={16} aria-hidden="true" />
            {copied ? "Return command copied" : "Copy return command"}
          </button>
          <a className={ACTION} href="#exercise-results">
            Return and review
          </a>
        </div>
        {error && (
          <p role="alert" className={`mt-2 text-sm ${TONE.warn.text}`}>
            Select and copy the command above. Clipboard access is unavailable.
          </p>
        )}
      </details>
    </div>
  );
}

export function ParticipantResults({
  id,
  customerName,
  customerStory,
  question,
}: {
  id: WeekId;
  customerName: string;
  customerStory: string;
  question: string;
}) {
  const [report, setReport] = useState<ParticipantReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [storageWarning, setStorageWarning] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const current = useRef<ParticipantReport | null>(null);
  const key = `agenteats-exercise-report:${id}`;
  const accept = useCallback(
    (text: string) => {
      const next = parseParticipantReport(text, id);
      if (current.current && Date.parse(next.exported_at) < Date.parse(current.current.exported_at))
        throw new Error(
          "A newer report is already displayed. Export your current checks instead of replacing them with an older report.",
        );
      current.current = next;
      setReport(next);
      setError(null);
      try {
        localStorage.setItem(key, JSON.stringify(next));
        setStorageWarning(false);
      } catch {
        setStorageWarning(true);
      }
      heading.current?.focus();
    },
    [id, key],
  );
  useEffect(() => {
    try {
      const saved = localStorage.getItem(key);
      if (saved) {
        const parsed = parseParticipantReport(saved, id);
        current.current = parsed;
        setReport(parsed);
      }
    } catch {
      setError(
        "The saved report could not be read. Import a fresh report from your current checks.",
      );
    }
    function importLink() {
      if (!window.location.hash.startsWith("#exercise=")) return;
      try {
        const text = decodeReportFragment(window.location.hash);
        if (text) accept(text);
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "The report could not be read.");
      }
      window.history.replaceState(
        window.history.state,
        "",
        `${window.location.pathname}${window.location.search}#exercise-results`,
      );
      heading.current?.focus();
    }
    importLink();
    window.addEventListener("hashchange", importLink);
    return () => window.removeEventListener("hashchange", importLink);
  }, [accept, id, key]);
  const passed = exercisePassed(report);
  return (
    <section
      id="exercise-results"
      aria-labelledby="participant-results-heading"
      className="scroll-mt-24 rounded-card border border-line-strong bg-raised p-5 sm:p-6"
    >
      <h2
        id="participant-results-heading"
        ref={heading}
        tabIndex={-1}
        className="font-display text-2xl font-bold focus-visible:outline-2 focus-visible:outline-focus"
      >
        Does my recovery check reject an incomplete fix?
      </h2>
      <p className="mt-3 text-sm leading-relaxed text-ink-2">
        Import the report from Code Editor. These are your practice cases and new cases, stored in
        this browser. They do not establish agent behavior or live recovery.
      </p>
      <label className="mt-4 block text-sm font-semibold">
        Import exercise report
        <input
          type="file"
          accept=".json,application/json"
          className="mt-2 block w-full min-w-0 text-sm file:mr-3 file:min-h-11"
          onChange={async (event) => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            if (!file) return;
            try {
              if (file.size > REPORT_LIMIT)
                throw new Error(
                  "This report is too large. Select the report JSON produced by workshop.py submit.",
                );
              accept(await file.text());
            } catch (cause) {
              setError(cause instanceof Error ? cause.message : "The report could not be read.");
            }
          }}
        />
      </label>
      {error && (
        <p role="alert" className={`mt-3 text-sm ${TONE.fail.text}`}>
          {error} An existing valid result stays unchanged.
        </p>
      )}
      {storageWarning && (
        <p role="status" className={`mt-3 text-sm ${TONE.warn.text}`}>
          Browser storage is unavailable. Keep your report file; reload will require importing it
          again.
        </p>
      )}
      <p
        role="status"
        className={`mt-5 text-xl font-semibold ${passed ? TONE.proven.text : "text-ink"}`}
      >
        {!report
          ? "No report loaded yet."
          : passed
            ? "Yes. Practice and new cases passed."
            : "Not yet. Open each suite to see which cases your check gets wrong."}
      </p>
      {report && (
        <>
          <p className="mt-2 text-sm text-ink-2">
            Exported <time dateTime={report.exported_at}>{formatMoment(report.exported_at)}</time>.
            Your own practice report; not live recovery evidence.
          </p>
          <div className="mt-4 space-y-4">
            {(["practice", "regression"] as const).map((name) => {
              const suite = report.suites.find((item) => item.suite === name);
              return (
                <details key={name} className="border-t border-line pt-3">
                  <summary className="min-h-11 cursor-pointer text-sm font-semibold">
                    {name === "practice" ? "Practice" : "New cases, frozen"}:{" "}
                    {suite
                      ? `${suite.outcomes.filter((row) => row.passed).length}/${suite.outcomes.length} cases passed`
                      : "Not included"}
                  </summary>
                  {suite ? (
                    <>
                      <p className="break-all font-mono text-xs text-ink-3">{suite.result_file}</p>
                      <ul className="mt-3 space-y-2 text-sm">
                        {suite.outcomes.map((row) => (
                          <li key={row.case} className="flex justify-between gap-3">
                            <span className="min-w-0 break-words">
                              {row.case.replaceAll("_", " ")}
                            </span>
                            <strong className={toneText(row.passed ? "PASS" : "FAIL")}>
                              {row.passed ? "PASS" : "FAIL"}
                            </strong>
                          </li>
                        ))}
                      </ul>
                    </>
                  ) : (
                    <p className="text-sm text-ink-2">
                      Run this suite and export a new report before completing the exercise.
                    </p>
                  )}
                </details>
              );
            })}
          </div>
          <p className="mt-4 text-sm text-ink-2">
            {report.history.results} retained check{" "}
            {report.history.results === 1 ? "result" : "results"} and {report.history.failed} failed{" "}
            {report.history.failed === 1 ? "run" : "runs"} retained in Code Editor. A negative case
            passes when your recovery check correctly rejects recovery.
          </p>
          <details className="mt-4">
            <summary className="min-h-11 cursor-pointer text-sm font-semibold">
              Files behind these results
            </summary>
            <dl className="space-y-3 text-xs">
              {Object.entries(report.artifacts).map(([name, digest]) => (
                <div key={name}>
                  <dt className="font-semibold">{name}</dt>
                  <dd className="mt-1 break-all font-mono text-ink-2">SHA-256 {digest}</dd>
                </div>
              ))}
            </dl>
            <p className="mt-3 text-sm text-ink-2">
              If you edit a file after exporting, run check and submit again. This browser cannot
              observe later editor changes.
            </p>
          </details>
        </>
      )}
      <div className="mt-6 border-t border-line-strong pt-5">
        <h3 className="font-display text-xl font-bold">Back to {customerName}</h3>
        <p className="mt-2 text-sm leading-relaxed text-ink-2">{customerStory}</p>
        <p className="mt-3 font-semibold leading-relaxed">{question}</p>
        <p className="mt-3 text-sm leading-relaxed text-ink-2">
          Read Recorded result alongside your checks: its run ID and what it proves, or that live
          proof is unavailable. Name one case your recovery check must reject.
        </p>
        <p className="mt-3 text-sm text-ink-2">
          {passed
            ? "Your imported recovery check passed. Customer recovery still requires a verified live receipt."
            : "Run the practice and new cases, then import their results. You can open the next step at any time."}
        </p>
      </div>
    </section>
  );
}
