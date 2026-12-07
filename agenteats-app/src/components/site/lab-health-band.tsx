import { Link } from "@tanstack/react-router";
import { TONE, toneOf } from "@/lib/status-tone";
import { labHealth } from "@/lib/workshop/lab-health";
import { useLiveRun } from "@/lib/workshop/use-live-run";
import { useStorefrontLab } from "@/lib/workshop/use-storefront-lab";
import { Route as RootRoute } from "@/routes/__root";
import { LINK } from "@/components/ops/control-styles";
import { PAGE } from "./page";

export function LabHealthBand() {
  const { gate } = RootRoute.useLoaderData();
  const lab = useStorefrontLab();
  const live = useLiveRun(lab ?? "midweek", gate.workspaceFiles && lab !== null);
  const health = lab && live.state === "ok" ? labHealth(lab, live.status) : null;
  if (!lab || !health) return null;
  const tone = TONE[toneOf(health.word)];
  return (
    <div className="border-b border-line bg-canvas" data-lab-health={lab}>
      <div
        className={`${PAGE} flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-1`}
        role="status"
      >
        <p className="text-sm text-ink-2">
          <strong className={`font-semibold ${tone.text}`}>{health.word}</strong> · {health.text}
        </p>
        <Link
          to="/lab/$eventId"
          params={{ eventId: lab }}
          search={{ step: health.step }}
          className={LINK}
        >
          {health.step === "impact" ? "Open the incident" : "Return to customer"}
        </Link>
      </div>
    </div>
  );
}
