import { POLICY_DENIALS } from "@/lib/workshop/policy-denials";
import { CommandList } from "./lab-flow";

/** Operate's Go deeper on Friday: which calls Cedar refuses, folded. */
export function PolicyDenials() {
  return (
    <CommandList summary="Which calls Cedar refuses">
      <div data-policy-denials className="space-y-3">
        <p className="max-w-[72ch] text-sm leading-relaxed text-ink-2">
          AgentCore Policy checks every call to the Gateway against Cedar statements before anything
          runs. The live run already makes these three refusals; none is a step to take.
        </p>
        <div
          className="relative overflow-x-auto"
          role="region"
          aria-label="Calls Cedar refuses"
          tabIndex={0}
        >
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-line-strong">
                <th scope="col" className="py-2 pr-3">
                  Call
                </th>
                <th scope="col" className="py-2 pr-3">
                  Asked by
                </th>
                <th scope="col" className="py-2">
                  Why Cedar refuses it
                </th>
              </tr>
            </thead>
            <tbody>
              {POLICY_DENIALS.map((row) => (
                <tr key={row.call} className="border-b border-line align-top last:border-0">
                  <td className="break-words py-2 pr-3 font-mono text-xs">{row.call}</td>
                  <td className="py-2 pr-3">{row.asker}</td>
                  <td className="py-2">{row.why}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="max-w-[72ch] text-sm leading-relaxed text-ink-2">
          When Cedar allows a call, the executor still checks the owner&apos;s registry row and its
          live session before it issues a single-use authorization. A refusal there reads DENIED by
          the executor on your receipt.
        </p>
      </div>
    </CommandList>
  );
}
