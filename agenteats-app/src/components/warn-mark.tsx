import { TriangleAlert } from "lucide-react";
import { TONE } from "@/lib/status-tone";

/** The amber mark that leads a warning box's first line. In dark the box is a plain graphite
 * card, so this mark and the words are what say it is a warning. Sized for small text: 16 px
 * sits on a 20 px line. */
export function WarnMark({ size = 16 }: { size?: number }) {
  return (
    <TriangleAlert size={size} aria-hidden="true" className={`mt-0.5 shrink-0 ${TONE.warn.text}`} />
  );
}
