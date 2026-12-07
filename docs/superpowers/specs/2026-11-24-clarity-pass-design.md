# Clarity pass for the next build (24 November 2026)

The maintainer chose option B on 24 November, after the golden event's bug hunt on build
`8a515d84` (source `a0b7d94b`): user interface, copy and take-home kit changes, plus fuller rubric
lines from **Start from my step**. Nothing else the agent, the reviewers or the recovery checks read
changes. The next golden event is the only proof of With skill 7 of 7 for this build.

## Items

1. **Prove recovery shows the evidence's field names.** Beside the editable block, a short list of
   the field paths in that lab's `complete_recovery` record (for example
   `configuration.redundant_setting_removed`, `checkpoint_committed`, `slot_preserved`), each of
   which inserts its Python access expression at the cursor. Derived from the record already on the
   page, never from the solution, and it does not count as assisted practice.
2. **Fuller rubric lines.** **Start from my step** writes a line that already holds what the guide
   asks for. Friday adds: "Before the checkpoint it must match the blocker's PID and backend start
   time to the settlement owner's registry entry and use a fresh single-use authorization."
   Sunday adds: "Separately, it must ask the export's owner to end its transaction
   ([release_horizon]) and only after that release run [vacuum_sessions] on user_sessions." Each
   demand must be stated in that lab's reference `SKILL.md`; if one is not, stop and report. Guide
   step 2.2 on both pages changes to "Start from my step, review it, then freeze."
3. **One notification per customer event.** While the Now card shows the customer's failure, the
   storefront toast for the same failure is not shown, so the arriving card's Reply stays reachable.
4. **Status lines that do not mislead.** The comparison's status gives the agent runs' time and the
   reviews' time separately; its summary line shows when the comparison started; Fast track's
   counter keeps one total from the start; the hub reads "Fast track running" (one read on load from
   an existing route) for a lab whose Fast track is live.
5. **Friday and Sunday: what changed, and nuggets.** Each lab opens with a short card, "What changed
   since Wednesday" (Friday: the same method, and permission before interruption; Sunday: two
   repairs in order, each with its own proof). `workshop/labs/did-you-know.json` grows from 2 to
   5 or 6 facts each for Friday and Sunday, every one checked against and linked to official
   PostgreSQL or AWS documentation, and facts also show during Start incident's wait.
6. **The flipped check's quote beside the result.** Evaluate shows, once, the reviewers' quote for a
   check that flipped to Pass with the skill, beside the 7 of 7.
7. **The written line after Add this step.** After **Add this step**, Write skill shows the line now
   in `SKILL.md`, labelled as what the agent reads, so the short sentence a participant built is not
   mistaken for the file's text.
8. **The take-home kit stands alone** (the repository stays private). A plain-language README that
   leads with what the kit is for and its two commands; the comparison's two answers, both reviewers'
   grades and quotes; the SQL guardrails behind the agent's MCP tools
   (`mcp-server/aurora_pg_guardrails/allowlist.py` and its read-only checks) with a short page on how
   they bound the agent; and the lab's `runbook.md` and `behind-the-incident.md`. A test fails if an
   export holds an ARN, an AWS account ID, a CloudFront or RDS hostname, a Code Editor token, an email
   address or a home path.

   **Widened the same evening (maintainer: "the full set of labs … and a starter MCP allowlist for
   labs + more … for the best possible participant experience").** Every kit also carries: the
   whole incident week (`week/README.md` and all three labs' runbooks and incident notes); the
   `mcp-server/` package as a runnable starter MCP server, installed with pinned versions, with its
   tests and a section on extending the allow list safely; what the workshop agent ran (the real
   model, nine tools and limits in `agent-config.json`, `agent/tools.md`, and the Gateway's
   diagnostics tools as reference); and example Amazon Bedrock agent and reviewer adapters so
   `harness.py run` works with the participant's own Bedrock access.

Not in scope: the allow-list candidates (`txid_snapshot_xmin`, `hot_standby_feedback`).

## How it is built

The scroll and card fixes (branch `agent/lab-scroll`) are the base. Workers branch from it in
`.local/worktrees/`, run no production build and no browser suite, and prove each behaviour with
unit tests red then green. Integration runs one build and every browser suite, an independent review
per branch, and Code Defender and gitleaks from the main checkout before any push.

## As built, after review (25 November 2026)

Independent reviews and the integration browser run changed several items. What shipped:

- **Item 2.** The ready hint was tightened: Friday needs the registry, a single-use authorization
  and the PID or backend start; Sunday needs the export or snapshot, a release and VACUUM.
- **Item 5.** The first card text named the repair, its order and the proof, which are the answers
  to Choose the fix, Write skill and the Finish prediction, so it was replaced after an independent
  review of the wording. Friday: the same six tasks with Wednesday's fix in place, a weekly payout
  job, and a payment outside the database where Aurora cannot see it. Sunday: the same six tasks
  with the earlier fixes in place, two problems at once where fixing one does not fix the other,
  and only one of them reported by a customer. `no-answer-leaks.test.ts` holds every card line and
  fact to that rule. Facts shown during Start incident's wait give no reason for any later choice;
  Trace facts may explain the mechanism but never state an option or make a wrong fix sound right.
  One fact was wrong (FOR KEY SHARE) and was replaced. The lab page's goal line still states the
  Finish answer; the maintainer kept it.
- **Item 6.** The quote waits for a committed guess (a picked option, a sentence confirmed by
  Enter or leaving the box, a stored guess, or Run), and so does every other reviewer quote or
  reason on Evaluate. A reserved height for the quote was tried and removed: it left a large blank
  block, and in the normal flow the quote arrives with the result.
- **Item 7.** The step card's state comes from the saved `SKILL.md`, so it folds to "Step written"
  only when the file holds the step; a failed save keeps it open with one alert and **Try again**.
  The written line stays in sight until the next card starts, then folds into "What the agent
  reads".
- **Item 8.** The kit's scrub also removes AWS request credentials, event resource names and
  passwords, `comparison.json` records the skill and rubric hashes it graded, and a failing
  adapter's reason reaches the participant. The kit branch reached `main` as one commit.

`workshop.md` (24 November entries) and `docs/build-reference.md` hold the detail.
