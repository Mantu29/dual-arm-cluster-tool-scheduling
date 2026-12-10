#!/usr/bin/env python3
"""
Feasibility sweep: run every greedy strategy on every instance size and report
how many produced schedules pass the full feasibility check, broken down by the
category of any violation. Useful as a reproducible correctness check before
release and for auditing which (strategy, instance) cells are feasible.

Example
-------
    python scripts/validate_all.py --run-start 1 --run-end 25
"""

import argparse
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cluster_tool_scheduler import load_spec, Scheduler, Validator  # noqa: E402

DEFAULT_DATA = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "data_newCH_Process.xlsx",
)

_CATEGORIES = {
    "not completed": "Completion", "missing step": "Completion",
    "overlaps": "Conflict", "Precedence": "Precedence",
    "Periodic": "Periodic", "ProcessDep": "ProcessDep", "IdleTime": "IdleTime",
}


def categorize(err):
    for key, label in _CATEGORIES.items():
        if key in err:
            return label
    return "Other"


def parse_args():
    p = argparse.ArgumentParser(description="Feasibility sweep over strategies and sizes.")
    p.add_argument("--data", default=os.environ.get("SCHEDULER_DATA_FILE", DEFAULT_DATA))
    p.add_argument("--run-start", type=int, default=1)
    p.add_argument("--run-end", type=int, default=25)
    p.add_argument("--strategies", nargs="+",
                   default=["spt", "lpt", "ema", "fopnr", "random"])
    p.add_argument("--wip-limit", type=int, default=3)
    p.add_argument("--random-seed", type=int, default=32)
    return p.parse_args()


def main():
    args = parse_args()
    load_spec(args.data)

    sizes = range(args.run_start, args.run_end + 1)
    tally = {s: {"total": 0, "fail": 0, "cats": defaultdict(int), "fails": []}
             for s in args.strategies}

    for strat in args.strategies:
        for i in sizes:
            for na, nb in ((i, i), (i, 0), (0, i)):
                if na == 0 and nb == 0:
                    continue
                s = Scheduler(na, nb, strategy=strat, wip_limit=args.wip_limit,
                              lookahead_depth=0, random_seed=args.random_seed)
                log, jobs = s.run()
                v = Validator(log, jobs)
                ok = v.run_all(quiet=True)
                tally[strat]["total"] += 1
                if not ok:
                    tally[strat]["fail"] += 1
                    cats = sorted(set(categorize(e) for e in v.errors))
                    for c in cats:
                        tally[strat]["cats"][c] += 1
                    tally[strat]["fails"].append((na, nb, cats))

    print(f"\n{'strategy':<10}{'runs':>6}{'FAIL':>6}{'pass%':>8}   error categories")
    for strat in args.strategies:
        t = tally[strat]
        passpct = 100 * (t["total"] - t["fail"]) / t["total"] if t["total"] else 100.0
        cats = ", ".join(f"{k}:{v}" for k, v in sorted(t["cats"].items()))
        print(f"{strat:<10}{t['total']:>6}{t['fail']:>6}{passpct:>7.1f}%   {cats}")

    print("\nFailing (num_a, num_b) per strategy:")
    any_fail = False
    for strat in args.strategies:
        fl = tally[strat]["fails"]
        if fl:
            any_fail = True
            shown = ", ".join(f"{na}A+{nb}B[{','.join(c)}]" for na, nb, c in fl)
            print(f"  {strat}: {shown}")
    if not any_fail:
        print("  (none - all produced schedules are feasible)")


if __name__ == "__main__":
    main()
