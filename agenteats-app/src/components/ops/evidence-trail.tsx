import { ArrowUpRight, Check, Circle, X } from "lucide-react";
import { TONE } from "@/lib/status-tone";
import { useOpenStep } from "@/lib/workshop/use-open-step";
import { evidenceRow, evidenceSummary, PROOFS } from "@/lib/workshop/evidence-trail";
import type { StepId, StepState } from "@/lib/workshop/steps";
import { useFastTrackCredit } from "@/lib/workshop/use-fast-track-credit";
import type { WeekId } from "@/lib/workshop/week";

/** Related artifacts with separate verdicts. A completed comparison is not a passing grade. */
export function EvidenceTrail({ lab, states }: { lab: WeekId; states: Record<StepId, StepState> }) {
  const navigate = useOpenStep(lab);
  const credit = useFastTrackCredit();
  const summary = evidenceSummary(states, credit);
  return (
    <section aria-labelledby="evidence-trail-heading" data-evidence-trail className="my-6">
      <h3 id="evidence-trail-heading" className="text-xl font-semibold">
        Your evidence, together
      </h3>
      <p className="mt-2 max-w-[65ch] text-base font-semibold" data-evidence-summary>
        {summary}
      </p>
      <p className="mt-1 max-w-[65ch] text-sm leading-relaxed text-ink-2">
        Each artifact answers a different question. Keep all three.
      </p>
      <ol className="mt-4 divide-y divide-line">
        {PROOFS.map((proof) => {
          const state = states[proof.step];
          const words = evidenceRow(proof.step, credit, state);
          const tone =
            state === "not-proven"
              ? TONE.fail
              : state === "done" && words.proof
                ? TONE.proven
                : TONE.neutral;
          const Icon = state === "done" ? Check : state === "not-proven" ? X : Circle;
          return (
            <li key={proof.step} className="grid gap-2 py-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <a
                  href={`/lab/${lab}?step=${proof.step}`}
                  onClick={(event) => navigate(proof.step, event)}
                  className="inline-flex min-h-11 items-center gap-2 rounded-pill text-sm font-semibold text-ink hover:underline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-focus"
                >
                  {proof.name} <ArrowUpRight aria-hidden="true" size={16} />
                </a>
                <span
                  className={`inline-flex items-center gap-1.5 text-xs font-semibold ${tone.text}`}
                >
                  <Icon aria-hidden="true" size={16} />
                  {state === "done"
                    ? words.done
                    : state === "not-proven"
                      ? "Not proven"
                      : "Evidence still needed"}
                </span>
              </div>
              <p className="text-sm font-semibold">{proof.question}</p>
              <p className="text-sm leading-relaxed text-ink-2">{words.detail}</p>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
