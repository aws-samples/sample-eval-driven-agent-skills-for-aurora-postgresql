"""Combine blind-regrade outputs from several comparison batches into one view.

A pre-registered design of N matched groups can end up split across batch
directories - a controller abort retains the completed groups and the remainder
runs as a separate batch, as the protocol requires. Each batch's regrade is
correct on its own, but the question was asked of all N groups together. This
merges the raw grades, re-derives every statistic over the union, collapses the
batch dimension so each arm is one row, and reports a one-sided Fisher exact
per criterion for each skill arm against the baseline.

The Fisher values are descriptive. Ten matched groups is a pilot; the rubric
says so, and this output repeats it rather than letting a p-value imply more.
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import pathlib
import sys

from blind_regrade import summarize

BASELINE_ARM = "baseline"


def fisher_one_sided(pass_a: int, n_a: int, pass_b: int, n_b: int) -> float:
    """Probability that arm B passes at least ``pass_b`` given the margins.

    Args:
        pass_a: Passes in the reference arm.
        n_a: Trials in the reference arm.
        pass_b: Passes in the comparison arm.
        n_b: Trials in the comparison arm.

    Returns:
        One-sided hypergeometric tail probability, exact for these sizes.
    """
    total_pass = pass_a + pass_b
    total = n_a + n_b
    denominator = math.comb(total, total_pass)
    tail = 0.0
    for k in range(pass_b, min(n_b, total_pass) + 1):
        remaining = total_pass - k
        if remaining > n_a:
            continue
        tail += math.comb(n_b, k) * math.comb(n_a, remaining) / denominator
    return round(tail, 4)


def load_batch(directory: pathlib.Path) -> tuple[list[dict], list[dict], int, str]:
    """Load one regrade output, refusing an incomplete one.

    Args:
        directory: Regrade output directory holding ``summary.json`` and
            ``raw-grades.json``.

    Returns:
        Raw results, blinded items, the repeat count, and the rubric hash.

    Raises:
        ValueError: If the regrade did not reach full coverage; a partial
            batch's grades are not missing at random and must not be pooled.
    """
    payload = json.loads((directory / "summary.json").read_text())
    if not payload["summary"]["complete"]:
        raise ValueError(f"{directory.name}: regrade incomplete, refusing to pool it")
    results = json.loads((directory / "raw-grades.json").read_text())
    return results, payload["items"], payload["repeats"], payload["rubric_sha256"]


def by_arm(results: list[dict], items: list[dict], criteria: list[str]) -> dict:
    """Majority-vote pass counts per arm and judge, with the batch collapsed."""
    arm_of = {i["item_id"]: i["arm"] for i in items}
    votes: dict[tuple, dict[str, list[str]]] = collections.defaultdict(
        lambda: collections.defaultdict(list)
    )
    for r in results:
        for cid, v in r["verdicts"].items():
            votes[(r["item_id"], r["model"])][cid].append(v["verdict"])
    counts: dict[tuple, dict[str, list[int]]] = collections.defaultdict(
        lambda: {c: [0, 0] for c in [*criteria, "full_pass"]}
    )
    for (item_id, model), by_cid in votes.items():
        key = (model, arm_of[item_id])
        majority = {c: collections.Counter(vs).most_common(1)[0][0] for c, vs in by_cid.items()}
        for cid in criteria:
            counts[key][cid][1] += 1
            counts[key][cid][0] += majority.get(cid) == "PASS"
        counts[key]["full_pass"][1] += 1
        counts[key]["full_pass"][0] += all(majority.get(c) == "PASS" for c in criteria)
    return {f"{model}|{arm}": v for (model, arm), v in counts.items()}


def fisher_table(arm_counts: dict, criteria: list[str]) -> dict:
    """One-sided Fisher exact of each skill arm against the baseline, per judge."""
    out: dict = {}
    models = sorted({k.split("|")[0] for k in arm_counts})
    arms = sorted({k.split("|")[1] for k in arm_counts} - {BASELINE_ARM})
    for model in models:
        base = arm_counts.get(f"{model}|{BASELINE_ARM}")
        if not base:
            continue
        for arm in arms:
            skill = arm_counts.get(f"{model}|{arm}")
            if not skill:
                continue
            out[f"{model}|{arm} vs {BASELINE_ARM}"] = {
                cid: fisher_one_sided(base[cid][0], base[cid][1], skill[cid][0], skill[cid][1])
                for cid in [*criteria, "full_pass"]
            }
    return out


def render(arm_counts: dict, criteria: list[str]) -> str:
    """Plain-text table, one row per judge and arm."""
    cols = [*criteria, "full_pass"]
    lines = ["arm".ljust(28) + " ".join(c[:9].ljust(9) for c in cols)]
    for key in sorted(
        arm_counts, key=lambda k: (k.split("|")[0], k.split("|")[1] != BASELINE_ARM, k)
    ):
        model = key.split("|")[0].split(".")[-1]
        arm = key.split("|")[1]
        cells = [f"{arm_counts[key][c][0]}/{arm_counts[key][c][1]}".ljust(9) for c in cols]
        lines.append(f"{model[:14]:<14}{arm:<14}" + " ".join(cells))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Merge regrade directories and write the combined summary."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+", type=pathlib.Path)
    parser.add_argument("--rubric", required=True, type=pathlib.Path)
    parser.add_argument("--out", required=True, type=pathlib.Path)
    args = parser.parse_args(argv)

    rubric = json.loads(args.rubric.read_text())
    criteria = [c["id"] for c in rubric["criteria"]]
    results: list[dict] = []
    items: list[dict] = []
    repeats: set[int] = set()
    hashes: set[str] = set()
    for directory in args.directories:
        r, i, n, h = load_batch(directory)
        results.extend(r)
        items.extend(i)
        repeats.add(n)
        hashes.add(h)
    if len(repeats) != 1 or len(hashes) != 1:
        print("Batches differ in repeat count or rubric; refusing to pool.", file=sys.stderr)
        return 1
    repeat_count = repeats.pop()

    arm_counts = by_arm(results, items, criteria)
    combined = {
        "sources": [str(d) for d in args.directories],
        "rubric_sha256": hashes.pop(),
        "repeats": repeat_count,
        "matched_groups": len(items) // 3 if len(items) % 3 == 0 else None,
        "items": len(items),
        "summary": summarize(results, items, rubric, repeat_count),
        "by_arm_all_batches": arm_counts,
        "fisher_one_sided_vs_baseline": fisher_table(arm_counts, criteria),
        "interpretation_boundary": rubric.get("decision", ""),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "combined-summary.json").write_text(json.dumps(combined, indent=1))
    print(render(arm_counts, criteria))
    print("\nself-agreement:", combined["summary"]["criterion_self_agreement"])
    print("\nFisher one-sided vs baseline (descriptive; pilot-sized):")
    for k, v in combined["fisher_one_sided_vs_baseline"].items():
        print(f"  {k.split('.')[-1]}: " + " ".join(f"{c[:8]}={p}" for c, p in v.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
