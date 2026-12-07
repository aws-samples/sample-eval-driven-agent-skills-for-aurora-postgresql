import { cardStatus, type LabProgress } from "@/lib/workshop/hub-progress";

/** What a hub lab card says of the participant's standing: the exercise or Fast track line, then
 * the saved receipt and finished run. */
export function LabStatusLines({ progress }: { progress: LabProgress }) {
  return (
    <>
      <p data-lab-status className="text-sm text-ink-2">
        {cardStatus(progress)}
      </p>
      {progress.receipt ? (
        <p className="text-sm text-ink-2">A live receipt is saved in this browser.</p>
      ) : null}
      {progress.finished ? (
        <p className="text-sm text-ink-2">
          {progress.finishedRun
            ? `You finished run ${progress.finishedRun}.`
            : "You finished this lab."}
        </p>
      ) : null}
    </>
  );
}
