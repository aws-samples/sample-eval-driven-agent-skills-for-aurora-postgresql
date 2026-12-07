# Super Bowl Sunday: the skill-evaluation playbook

**Lesson:** Repair order and independent mechanisms. **Authored criterion:** `procedure.pass`.

Follow the [shared playbook](../../docs/skill-evaluation-playbook.md) alongside this lab's
[operating runbook](runbook.md) and [live operations](live-operations.md). Use `sunday` as the
lab argument. Your authored files and immutable attempts live in `my-work/03-super-bowl-sunday/`.

Capture the symptom, define expected behavior, freeze the expected behavior and rubric, compare
fresh agent recommendations while you calibrate the grader, review both answers, try the reserved
business case, then operate and verify the repair with your own receipt. A grader edit needs only
`check-grader` and then the reserved check; a rubric edit needs a new freeze and a new comparison.
Keep a passing Without skill result when the evidence supports it; learning completion does not approve
this skill for production use.

`grader.py` is the focused teaching check. `evaluator.py` remains the operating recovery
check. The agent is read-only; the participant performs authorized operations. The comparison
uses your frozen rubric on a continuing live incident, not identical restored snapshots or
all development cases. Private held-out agent evaluation and human timing remain unproved.

Historical Midweek analysis is retained in the [5 October review](../../docs/reviews/2026-10-05-midweek-result.md).
