import labels from "../../../../workshop/labs/tool-labels.json" with { type: "json" };

/* A plain label for each tool the AgentEats Agent can call. `workshop/labs/tool-labels.json`
 * holds them for the app and for the terminal `watch` command; the raw name stays beside the
 * label because participants search CloudWatch by it. A tool with no label shows its raw name. */

const TOOLS: Readonly<Record<string, string>> = labels.tools;

/** The plain label for a tool name, or null when the tool has none. */
export function toolLabel(tool: string): string | null {
  return Object.hasOwn(TOOLS, tool) ? TOOLS[tool] : null;
}

/** One line of text for a tool: "Label (raw_name)", or the raw name alone. */
export function toolText(tool: string): string {
  const label = toolLabel(tool);
  return label ? `${label} (${tool})` : tool;
}
