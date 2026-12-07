import { useRef, useState } from "react";
import { TONE } from "@/lib/status-tone";
import { downloadBytes } from "@/lib/browser-files";
import { kitFile } from "@/lib/workshop/kit";
import type { LabCard } from "@/lib/workshop/lab-cards";
import { loadKit } from "@/lib/workshop/lab-records";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import type { WeekId } from "@/lib/workshop/week";
import { ACTION } from "./control-styles";
import { RelayAction } from "./relay-action";

type KitState =
  { kind: "idle" } | { kind: "requested"; name: string } | { kind: "failed"; reason: string };

/** Export and download the lab's kit: `loop export` writes the ZIP on the host; once it settles the app
 * reads it back (`GET …/kit`), checks its SHA-256 and requests the browser download. */
export function ExportKit({
  lab,
  card,
  filled = false,
}: {
  lab: WeekId;
  card: LabCard;
  /** The export is the view's one filled action, as in the key takeaways dialog. */
  filled?: boolean;
}) {
  const work = useLabWork();
  const [state, setState] = useState<KitState>({ kind: "idle" });
  const saving = useRef(false);
  const save = async () => {
    if (saving.current) return;
    saving.current = true;
    try {
      await saveKit();
    } finally {
      saving.current = false;
    }
  };
  const saveKit = async () => {
    const read = await loadKit(lab);
    if (read.state !== "ok") {
      setState({
        kind: "failed",
        reason: read.state === "missing" ? "No testing kit on your host yet." : read.reason,
      });
      return;
    }
    if (read.value.current !== true) {
      work.refresh();
      setState({
        kind: "failed",
        reason: "Your work has changed. Export the updated kit to download it.",
      });
      return;
    }
    const file = await kitFile(read.value);
    if (!file) {
      setState({
        kind: "failed",
        reason: "The kit did not match its SHA-256, so nothing was saved. Download it again.",
      });
      return;
    }
    downloadBytes(file.name, file.bytes, "application/zip");
    setState({ kind: "requested", name: file.name });
  };
  const kit = work.kit;
  return (
    <div>
      <RelayAction
        lab={lab}
        card={kit && !kit.current ? { ...card, button: "Export updated kit" } : card}
        expectedRun={null}
        blocked={null}
        filled={filled}
        hideDoneResult={kit?.current !== true}
        onSettled={(job) => {
          if (job.status === "completed") void save();
        }}
      />
      {kit && !filled ? (
        <p className="mt-2 text-sm text-ink-2">
          Last export:{" "}
          <time dateTime={kit.created_at}>{new Date(kit.created_at).toLocaleString()}</time>.
          {kit.run_id ? (
            <>
              {" "}
              Run <code>{kit.run_id}</code>.
            </>
          ) : null}
          {kit.current ? "" : " Export again to include your current work."}
        </p>
      ) : null}
      {kit?.current && !filled ? (
        <button type="button" className={`${ACTION} mt-2`} onClick={() => void save()}>
          Save the testing kit again
        </button>
      ) : null}
      <p
        role="status"
        className={`mt-2 text-sm ${state.kind === "failed" ? TONE.fail.text : "text-ink-2"}`}
      >
        {state.kind === "requested" && kit?.current
          ? `Download requested for ${state.name}. Check Downloads for your ZIP. Its README has the commands for both Python checks.`
          : state.kind === "failed"
            ? state.reason
            : ""}
      </p>
    </div>
  );
}
