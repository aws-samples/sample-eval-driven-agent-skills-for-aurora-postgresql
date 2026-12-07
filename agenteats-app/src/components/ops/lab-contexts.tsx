import type { ReactNode } from "react";
import { PyEditorsContext, type PyEditors } from "@/lib/workshop/py-editors-context";
import { SkillEditorContext } from "@/lib/workshop/skill-editor-context";
import type { LabWork } from "@/lib/workshop/lab-work-context";
import type { SkillEditor } from "@/lib/workshop/use-skill-editor";
import { PendingFreezeContext, usePendingFreeze } from "@/lib/workshop/pending-freeze";
import { LabWorkProvider } from "./lab-work";

/** What both halves of the lab page read: the three editors (SKILL.md, grader.py, evaluator.py)
 * and the lab's records. The left panel and the step column are both inside it, so a result the
 * column's buttons produce is read beside the editors without a second poll. */
export function LabContexts({
  editor,
  pyEditors,
  work,
  children,
}: {
  editor: SkillEditor;
  pyEditors: PyEditors;
  /** The lab's records, read once by the page (`useLabWorkRead`). */
  work: LabWork;
  children: ReactNode;
}) {
  const pendingFreeze = usePendingFreeze(work.lab, work);
  return (
    <SkillEditorContext.Provider value={editor}>
      <PyEditorsContext.Provider value={pyEditors}>
        <LabWorkProvider key={work.lab} work={work}>
          <PendingFreezeContext.Provider value={pendingFreeze}>
            {children}
          </PendingFreezeContext.Provider>
        </LabWorkProvider>
      </PyEditorsContext.Provider>
    </SkillEditorContext.Provider>
  );
}
