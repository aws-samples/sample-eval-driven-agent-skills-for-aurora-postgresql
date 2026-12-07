import { LAB_CLI } from "@/lib/workshop/lab-flow";
import { WEEK, cliLab, type WeekId } from "@/lib/workshop/week";
import { LabCommand, LabFile } from "./lab-flow";

const READING_HEADING = "text-sm font-semibold";
const READING = "mt-1 max-w-[65ch] text-sm leading-relaxed text-ink-2";

/** The incident in engineering terms, for Customer impact's Go deeper: what set it off, the
 * question the lab answers, the cause, what happens in PostgreSQL, the first clues, what to
 * measure, the live inspection command and the source files. The repair and its proof wait for
 * Return to customer (`RepairReading`), so the first task stays on the symptom. Scenario
 * reference, not live telemetry. */
export function EngineeringReading({ id }: { id: WeekId }) {
  const incident = WEEK.find((item) => item.id === id)!;
  const sections: [string, string][] = [
    ["What changed?", incident.incident_trigger],
    ["Your question", incident.lab_question],
    ["Cause", incident.cause_summary],
    ["What happens in PostgreSQL?", incident.what_is_actually_happening],
    ["First diagnostic clues", incident.what_sousql_sees_first],
  ];
  return (
    <section aria-label="Engineering view" data-engineering-reading className="space-y-4">
      <p className="text-xs text-ink-2">Scenario reference, not live telemetry.</p>
      {sections.map(([title, text]) => (
        <div key={title}>
          <h4 className={READING_HEADING}>{title}</h4>
          <p className={READING}>{text}</p>
        </div>
      ))}
      <div>
        <h4 className={READING_HEADING}>What to measure and reconcile</h4>
        <ul className="mt-1 list-disc space-y-2 pl-5 text-sm leading-relaxed text-ink-2">
          {incident.required_observations.map((observation) => (
            <li key={observation}>{observation}</li>
          ))}
        </ul>
      </div>
      <div>
        <h4 className={READING_HEADING}>Inspect the live incident</h4>
        <LabCommand
          command={`${LAB_CLI} live ${cliLab(id)} inspect`}
          label="Copy live inspection command"
        />
        <p className={READING}>Start the traffic and the incident first.</p>
      </div>
      <div>
        <h4 className={READING_HEADING}>Source files for the workers and incident controls</h4>
        <LabFile path={`workshop/live/${id}_runtime.py`} label="Incident script" />
        <LabFile path="scripts/workshop.py" label="CLI entry point" />
      </div>
    </section>
  );
}

/** The repair and how it is proven, for Return to customer's Go deeper: read once the participant
 * has made the repair, not before. Scenario reference, not live telemetry. */
export function RepairReading({ id }: { id: WeekId }) {
  const incident = WEEK.find((item) => item.id === id)!;
  return (
    <section aria-label="The repair in engineering terms" data-repair-reading className="space-y-4">
      <p className="text-xs text-ink-2">Scenario reference, not live telemetry.</p>
      <div>
        <h4 className={READING_HEADING}>Fix and verify</h4>
        <p className={READING}>{incident.recovery_summary}</p>
      </div>
      <div>
        <h4 className={READING_HEADING}>Recovery sequence and independent proof</h4>
        <p className={READING}>{incident.correct_outcome_and_proof}</p>
        <p className={READING}>
          Available tools do not establish that every required observation has been collected.
          Missing evidence stays unknown.
        </p>
      </div>
    </section>
  );
}
