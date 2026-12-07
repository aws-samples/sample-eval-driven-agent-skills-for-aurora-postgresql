"""Completed reference solutions for the workshop's authoring tasks.

**Do not delete this file.** It is not here to make the directory importable —
the modules are named with numeric prefixes (`01_…`) so they sort in the order a
participant meets them, which means they are not valid Python identifiers and are
loaded by path rather than by `import`.

It exists so `mypy` applies `[mypy-checkpoints.*]` to them. Without it, mypy names
the module `01_defect_evidence_evaluator` rather than
`checkpoints.01_defect_evidence_evaluator`,
the glob never matches, and `disallow_untyped_defs` is silently not enforced —
mypy still reports `Success` while an untyped checkpoint slips through. Verified
both ways: removing this file makes an untyped function here pass, and restoring
it produces `error: Function is missing a type annotation`.

A checkpoint is a reference solution someone loads mid-task when they have run out
of time. An untyped or subtly wrong one is worse than no checkpoint at all, which
is why it is held to the same strictness as the domain package.
"""
