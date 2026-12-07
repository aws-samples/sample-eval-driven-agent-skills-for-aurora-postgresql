import { toolLabel } from "@/lib/workshop/tool-labels";

/** A tool's plain label with its raw name beside it in small muted mono; the raw name alone when
 * the tool has no label. */
export function ToolName({ tool, className }: { tool: string; className?: string }) {
  const label = toolLabel(tool);
  if (!label) {
    return <code className={className}>{tool}</code>;
  }
  return (
    <span className={`min-w-0 [overflow-wrap:anywhere] ${className ?? ""}`} data-tool-name={tool}>
      <span className="font-semibold">{label}</span>{" "}
      <code className="font-mono text-xs font-normal text-ink-2">{tool}</code>
    </span>
  );
}
