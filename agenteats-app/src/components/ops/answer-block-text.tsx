import type { ReactNode } from "react";
import type { AnswerBlock } from "@/lib/workshop/agent-answers";

/** One block of an agent's answer as shown, its Markdown markers already removed: a heading, a
 * list item with its marker, a line of code or a paragraph. `children` is the block's text, which
 * a caller may mark. */
export function AnswerBlockText({ block, children }: { block: AnswerBlock; children: ReactNode }) {
  if (block.kind === "heading")
    return <p className="mt-2 text-sm font-semibold first:mt-0">{children}</p>;
  if (block.kind === "code") return <p className="font-mono text-xs">{children}</p>;
  if (block.kind === "item")
    return (
      <p
        className="grid grid-cols-[1.5rem_minmax(0,1fr)] text-sm"
        style={{ marginLeft: `${block.depth}rem` }}
      >
        <span aria-hidden={block.label === "•" ? true : undefined} className="text-ink-3">
          {block.label}
        </span>
        <span>{children}</span>
      </p>
    );
  return <p className="text-sm">{children}</p>;
}
