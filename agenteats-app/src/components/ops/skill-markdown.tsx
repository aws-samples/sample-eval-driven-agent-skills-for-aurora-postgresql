import { createElement, type ReactNode } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

type Level = 1 | 2 | 3 | 4 | 5 | 6;

const HEADING = [
  "mt-2 text-xl font-semibold text-ink",
  "mb-3 mt-7 text-base font-semibold text-ink",
  "mb-2 mt-5 font-semibold text-ink",
];

function plainText(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(plainText).join("");
  if (node && typeof node === "object" && "props" in node)
    return plainText((node.props as { children?: ReactNode }).children);
  return "";
}

/** A Markdown heading one step inside the page: `#` renders at `level`, `##` one below, and
 * nothing goes past `h6`, so a document never adds a page title of its own. With `anchors` each
 * heading carries its text as `data-runbook-heading` and can take focus, so a link elsewhere on
 * the page can scroll to it. */
function heading(depth: number, level: Level, anchors: boolean) {
  const Heading = ({ children }: { children?: ReactNode }) =>
    createElement(
      `h${Math.min(6, level + depth - 1)}`,
      {
        className: HEADING[Math.min(depth, 3) - 1],
        ...(anchors ? { "data-runbook-heading": plainText(children), tabIndex: -1 } : {}),
      },
      children,
    );
  return Heading;
}

/** Source documents are content, including their task marks, never executable UI. `level` is
 * the heading level a document's own `#` takes on this page. */
export function SkillMarkdown({
  text,
  level = 3,
  anchors = false,
}: {
  text: string;
  level?: Level;
  anchors?: boolean;
}) {
  const content = text.replace(/^---\r?\n[\s\S]*?\r?\n---(?:\r?\n|$)/, "");
  return (
    <div className="skill-markdown min-w-0 max-w-[80ch] break-words text-sm leading-relaxed text-ink-2 [&_p]:my-3 [&_ul]:my-3 [&_ul]:list-disc [&_ul]:pl-6 [&_ol]:my-3 [&_ol]:list-decimal [&_ol]:pl-6 [&_li]:my-1 [&_strong]:text-ink [&_a]:text-accent-ink [&_a]:underline [&_a]:underline-offset-4 [&_a]:focus-visible:outline-2 [&_a]:focus-visible:outline-focus [&_code]:rounded-sm [&_code]:bg-tile [&_code]:px-1 [&_code]:font-mono [&_code]:text-xs [&_pre]:my-4 [&_pre]:overflow-x-auto [&_pre]:rounded-sm [&_pre]:bg-tile [&_pre]:p-4 [&_pre_code]:p-0 [&_blockquote]:my-4 [&_blockquote]:border-l [&_blockquote]:border-line-strong [&_blockquote]:pl-4 [&_th]:border-b [&_th]:border-line-strong [&_th]:p-3 [&_th]:text-left [&_th]:text-ink [&_td]:border-b [&_td]:border-line [&_td]:p-3 [&_hr]:my-6 [&_hr]:border-line-strong">
      <Markdown
        remarkPlugins={[remarkGfm]}
        skipHtml
        components={{
          h1: heading(1, level, anchors),
          h2: heading(2, level, anchors),
          h3: heading(3, level, anchors),
          h4: heading(4, level, anchors),
          h5: heading(5, level, anchors),
          h6: heading(6, level, anchors),
          table: ({ children }) => (
            <div
              className="my-4 relative overflow-x-auto"
              role="region"
              aria-label="Skill table"
              tabIndex={0}
            >
              <table className="w-full">{children}</table>
            </div>
          ),
          input: ({ checked }) => (
            <span aria-label={checked ? "Checked item" : "Unchecked item"}>
              {checked ? "✓ " : "○ "}
            </span>
          ),
          img: ({ alt }) => <span>{alt}</span>,
        }}
      >
        {content}
      </Markdown>
    </div>
  );
}
