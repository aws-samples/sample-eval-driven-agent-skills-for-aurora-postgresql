import { AGENT_LABEL } from "./agent-name";

/** Friday's three refusals, as the live run's Cedar statements make them
 * (`workshop/live/executor_policies.py`, `diagnostics_policies.py`). Read-only: nothing here
 * is a step to take. */
export const POLICY_DENIALS: { call: string; asker: string; why: string }[] = [
  {
    call: "request_checkpoint (any executor tool)",
    asker: `The ${AGENT_LABEL}`,
    why: "The forbid statement forbid-agent-executor refuses the agent every executor tool, and a forbid wins over any permit. The agent recommends; you operate.",
  },
  {
    call: "terminate_backend for owner settlement",
    asker: "You, with Try terminating the payout job",
    why: "The terminate_backend permit requires owner eta. No permit covers settlement, so Cedar denies by default.",
  },
  {
    call: "request_checkpoint for owner eta",
    asker: "You, naming the wrong owner",
    why: "The request_checkpoint permit requires owner settlement, so the wrong owner matches no permit.",
  },
];
