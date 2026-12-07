import { PanelRightClose, PanelRightOpen } from "lucide-react";
import { useContext } from "react";
import { EditorWidth } from "@/lib/workshop/editor-width";

/** Sets the task aside, or brings it back. Only where the editor sits beside the task: on narrow
 * screens the two are already stacked at full width. */
export function WidenEditor() {
  const width = useContext(EditorWidth);
  if (!width) return null;
  const Icon = width.wide ? PanelRightOpen : PanelRightClose;
  return (
    <button
      type="button"
      data-widen-editor={width.wide ? "wide" : "beside"}
      onClick={() => width.setWide(!width.wide)}
      className="hidden min-h-9 items-center gap-1.5 rounded-pill px-2 text-sm font-semibold text-accent-ink hover:bg-raised focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus lg:inline-flex"
    >
      <Icon size={16} aria-hidden="true" />
      {width.wide ? "Show the task" : "Widen the editor"}
    </button>
  );
}
