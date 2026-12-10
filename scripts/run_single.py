#!/usr/bin/env python3
"""
Run one instance (num_a type-A + num_b type-B wafers) under one or more
dispatching strategies, print a summary table, write a benchmark CSV, and
export detailed text/Gantt outputs for a chosen "detail" strategy.

Example
-------
    python scripts/run_single.py --num-a 5 --num-b 5 --strategies spt lpt ema fopnr
    python scripts/run_single.py --num-a 25 --num-b 25 --strategies adrs --adrs-depth 2
"""

import argparse
import os
import sys
import time

# Make the package importable when this script is run directly.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cluster_tool_scheduler import (  # noqa: E402
    load_spec,
    Scheduler,
    Validator,
    write_benchmark_summary,
    export_detail_outputs,
)

DEFAULT_DATA = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "data_newCH_Process.xlsx",
)


def parse_args():
    p = argparse.ArgumentParser(description="Run a single cluster-tool scheduling instance.")
    p.add_argument("--data", default=os.environ.get("SCHEDULER_DATA_FILE", DEFAULT_DATA),
                   help="Path to the instance .xlsx workbook (sheets 'A' and 'B').")
    p.add_argument("--num-a", type=int, default=25, help="Number of type-A wafers.")
    p.add_argument("--num-b", type=int, default=25, help="Number of type-B wafers.")
    p.add_argument("--strategies", nargs="+", default=["spt"],
                   help="Dispatching strategies to run: random spt lpt ema fopnr adrs.")
    p.add_argument("--detail-strategy", default=None,
                   help="Strategy to export detailed schedules/Gantt for (default: first strategy).")
    p.add_argument("--wip-limit", type=int, default=3, help="Max concurrent jobs in the tool.")
    p.add_argument("--adrs-depth", type=int, default=2, help="ADRS rollout depth.")
    p.add_argument("--random-seed", type=int, default=32, help="Seed for the RANDOM strategy.")
    p.add_argument("--output-dir", default="outputs", help="Directory for CSV and detailed outputs.")
    p.add_argument("--verbose", action="store_true", help="Print per-dispatch tracing.")
    return p.parse_args()


def main():
    args = parse_args()
    detail_strategy = args.detail_strategy or args.strategies[0]
    os.makedirs(args.output_dir, exist_ok=True)

    print(f"Loading data from: {args.data}")
    load_spec(args.data)

    detail_bundle = None
    results = []

    print(f"\n{'Config':<12} {'Strat':<8} {'Makespan':>10} {'Status':>10} {'Time':>10}")
    print("-" * 56)

    for strategy in args.strategies:
        t0 = time.time()
        scheduler = Scheduler(
            args.num_a,
            args.num_b,
            strategy=strategy,
            wip_limit=args.wip_limit,
            lookahead_depth=args.adrs_depth if strategy == "adrs" else 0,
            rollout_policies=("spt", "lpt", "ema", "fopnr"),
            random_seed=args.random_seed,
            verbose=args.verbose and strategy == detail_strategy,
        )
        log, jobs = scheduler.run()
        elapsed = time.time() - t0

        validator = Validator(log, jobs)
        ok = validator.run_all(quiet=True)
        status = "OK" if ok else f"FAIL({len(validator.errors)})"

        results.append({
            "strategy": strategy,
            "makespan": scheduler.t,
            "status": status,
            "runtime": elapsed,
        })

        print(
            f"{args.num_a}A+{args.num_b}B".ljust(12)
            + f" {strategy.upper():<8}"
            + f" {scheduler.t:>10.2f}"
            + f" {status:>10}"
            + f" {elapsed:>10.3f}s"
        )

        if strategy == detail_strategy:
            detail_bundle = (log, jobs, scheduler.t)

    summary_path = os.path.join(args.output_dir, f"{args.num_a}A_{args.num_b}B_benchmark.csv")
    write_benchmark_summary(summary_path, results)

    # Ensure a detail bundle exists even if the detail strategy was not in the list.
    if detail_bundle is None:
        scheduler = Scheduler(
            args.num_a,
            args.num_b,
            strategy=detail_strategy,
            wip_limit=args.wip_limit,
            lookahead_depth=args.adrs_depth if detail_strategy == "adrs" else 0,
            rollout_policies=("spt", "lpt", "ema", "fopnr"),
            random_seed=args.random_seed,
            verbose=args.verbose,
        )
        log, jobs = scheduler.run()
        detail_bundle = (log, jobs, scheduler.t)

    detail_paths = export_detail_outputs(
        args.output_dir,
        detail_strategy,
        args.num_a,
        args.num_b,
        detail_bundle[0],
        detail_bundle[1],
        detail_bundle[2],
    )

    print(f"\nBenchmark summary written to: {summary_path}")
    print("Detailed outputs:")
    for label, path in detail_paths.items():
        print(f"  {label}: {path}")


if __name__ == "__main__":
    main()
