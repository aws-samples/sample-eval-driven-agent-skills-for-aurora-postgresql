import { useEffect, useRef } from "react";
import { Download } from "lucide-react";
import { downloadText } from "@/lib/browser-files";
import { LAB_FOLDER, type WeekId } from "@/lib/workshop/week";
import { LINK } from "./control-styles";
import { SkillMarkdown } from "./skill-markdown";

/* The lab runbooks, bundled at build time like the scaffolds (`lab-bundle.ts`). The runbook is
 * the participant's reading, the same file Code Editor opens at `labs/<NN>/runbook.md`; it holds
 * no solution. Bundling keeps it readable when the workspace host cannot be reached and needs no
 * route. This file loads only when the Runbook view is first shown (`runbook-view-lazy.tsx`). */
const RUNBOOKS = import.meta.glob<string>("../../../../labs/*/runbook.md", {
  eager: true,
  query: "?raw",
  import: "default",
});

function runbookOf(lab: WeekId): string | undefined {
  const folder = LAB_FOLDER[lab];
  return Object.entries(RUNBOOKS).find(([path]) => path.endsWith(`/${folder}/runbook.md`))?.[1];
}

/** Where to scroll: a heading, and a count that changes with each request so the same heading
 * can be asked for again. */
export type RunbookTarget = { heading: string; n: number } | null;

const LIT_MS = 2_500;

/** Lab `lab`'s runbook, read-only, rendered as Markdown, with a button that downloads it. A
 * request for a heading scrolls to it, moves focus there and marks it for a moment; a heading the
 * runbook lacks leaves the top. */
export default function RunbookView({ lab, target }: { lab: WeekId; target: RunbookTarget }) {
  const root = useRef<HTMLDivElement>(null);
  const text = runbookOf(lab);
  useEffect(() => {
    const headings = root.current?.querySelectorAll<HTMLElement>("[data-runbook-heading]");
    const found = [...(headings ?? [])].find(
      (item) => item.dataset.runbookHeading === target?.heading,
    );
    if (!found) {
      if (target) root.current?.scrollIntoView({ block: "nearest" });
      return;
    }
    found.scrollIntoView({ block: "start" });
    found.focus({ preventScroll: true });
    found.setAttribute("data-runbook-target", "");
    const timer = window.setTimeout(() => found.removeAttribute("data-runbook-target"), LIT_MS);
    return () => {
      window.clearTimeout(timer);
      found.removeAttribute("data-runbook-target");
    };
  }, [target]);
  if (!text)
    return (
      <p role="status" className="text-sm text-ink-2">
        The runbook is not bundled with this page. Open it in Code Editor.
      </p>
    );
  return (
    <div
      ref={root}
      data-runbook-view={lab}
      className="rounded-card bg-raised p-4 [&_[data-runbook-target]]:rounded-sm [&_[data-runbook-target]]:bg-tile [&_[data-runbook-target]]:outline-2 [&_[data-runbook-target]]:outline-offset-2 [&_[data-runbook-target]]:outline-focus"
    >
      <p className="mb-3 flex justify-end">
        <button
          type="button"
          data-runbook-download
          className={LINK}
          onClick={() => downloadText(`${LAB_FOLDER[lab]}-runbook.md`, text)}
        >
          <Download size={14} aria-hidden="true" /> Download runbook.md
        </button>
      </p>
      <SkillMarkdown text={text} level={3} anchors />
    </div>
  );
}
