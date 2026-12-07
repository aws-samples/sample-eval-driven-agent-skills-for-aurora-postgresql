import terms from "../../../../workshop/exercises/terms.json";

/** Native disclosures support focus, Enter/Space and tap without hover-only definitions. */
export function Term({ name }: { name: string }) {
  const meaning = terms.find(([term]) => term === name)?.[1];
  return (
    <details className="my-2 text-sm">
      <summary className="min-h-11 cursor-pointer py-2 font-semibold focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-focus">
        {name}: definition
      </summary>
      <p className="max-w-[65ch] text-ink-2">{meaning}</p>
    </details>
  );
}

/** The workshop's terms as a table, with AgentCore's own vocabulary folded under it. */
export function WorkshopTerms({ query = "" }: { query?: string }) {
  const visible = terms.filter((row) => row.some((text) => text.toLowerCase().includes(query)));
  if (!visible.length) return null;
  return (
    <>
      <table className="w-full text-left text-sm">
        <thead>
          <tr>
            <th className="p-2">Term</th>
            <th className="p-2">What it means in this workshop</th>
          </tr>
        </thead>
        <tbody>
          {visible.map(([term, meaning]) => (
            <tr key={term} className="border-t border-line">
              <th scope="row" className="p-2 align-top font-semibold">
                {term}
              </th>
              <td className="p-2 text-ink-2">{meaning}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <details className="mt-5 text-sm">
        <summary className="min-h-11 cursor-pointer py-2 font-semibold focus-visible:outline-2 focus-visible:outline-focus">
          View details: AgentCore terminology
        </summary>
        <p className="mt-2 text-ink-2">
          Runtime hosts the agent. Gateway exposes its tools, and Policy enforces the permissions
          before a tool runs. An evaluation grades evidence afterward; it does not authorize an
          action. This workshop normally uses two model judges in its backend. Its experimental
          AgentCore code-based evaluators invoke those judges through Lambda, so they remain model
          graders. The local Python reconciliation grader checks business records directly.
        </p>
        <p className="mt-2 text-ink-2">
          AgentCore on-demand evaluation accepts OpenTelemetry spans. A new evaluation of an old
          trace remains a recorded run. Local policy schema tests do not prove deployed enforcement.
          Official documentation checked 5 October 2026:{" "}
          <a
            className="underline"
            href="https://docs.aws.amazon.com/bedrock-agentcore/latest/APIReference/API_Evaluate.html"
          >
            Evaluate
          </a>
          ,{" "}
          <a
            className="underline"
            href="https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/code-based-evaluators.html"
          >
            code-based evaluators
          </a>
          ,{" "}
          <a
            className="underline"
            href="https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-enforcement-modes.html"
          >
            Policy enforcement
          </a>
          .
        </p>
      </details>
    </>
  );
}
