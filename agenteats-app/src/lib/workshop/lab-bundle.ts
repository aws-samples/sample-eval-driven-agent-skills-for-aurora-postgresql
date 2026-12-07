import { buildLabFlows, type LabFlow } from "./lab-flow";
import type { WeekId } from "./week";

/* The lab files Vite bundles at build time. A lab joins the authoring flow when its
 * manifest and scaffold land in labs/<NN-name>/; no code change is needed. A lab whose
 * files disagree reports its problem on its own page and leaves the other labs running. */
const LABS = buildLabFlows({
  manifests: import.meta.glob<unknown>("../../../../labs/*/lab.json", {
    eager: true,
    import: "default",
  }),
  scaffolds: import.meta.glob<string>("../../../../labs/*/SKILL.scaffold.md", {
    eager: true,
    query: "?raw",
    import: "default",
  }),
  operations: import.meta.glob<string>("../../../../labs/*/live-operations.md", {
    eager: true,
    query: "?raw",
    import: "default",
  }),
});

export function labFlow(id: WeekId): LabFlow | undefined {
  return LABS.flows[id];
}

export function labFlowProblem(id: WeekId): string | undefined {
  return LABS.problems[id];
}
