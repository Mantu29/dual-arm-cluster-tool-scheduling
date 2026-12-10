#!/usr/bin/env python3
"""
Minimal end-to-end example: load an instance, schedule it, validate, print.

Run from the repository root:
    python examples/quickstart.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cluster_tool_scheduler import load_spec, Scheduler, Validator

DATA = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "data_newCH_Process.xlsx",
)


def main():
    load_spec(DATA)

    num_a, num_b = 3, 3
    for strategy in ("spt", "lpt", "ema", "fopnr", "random", "adrs"):
        sched = Scheduler(
            num_a, num_b,
            strategy=strategy,
            wip_limit=3,
            lookahead_depth=2,                 # only used by ADRS
            rollout_policies=("spt", "lpt", "ema", "fopnr"),
            random_seed=32,
        )
        log, jobs = sched.run()
        ok = Validator(log, jobs).run_all(quiet=True)
        status = "feasible" if ok else "INFEASIBLE"
        print(f"{strategy.upper():<7} {num_a}A+{num_b}B  "
              f"makespan={sched.t:8.2f}  schedule={status}")


if __name__ == "__main__":
    main()
