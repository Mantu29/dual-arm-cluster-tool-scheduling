#!/usr/bin/env python3
"""
Batch experiment driver.

For every instance size i in [run-start, run-end] and every configuration
(i A + i B), (i A + 0 B), (0 A + i B), run each requested greedy strategy and
each requested ADRS depth. Detailed per-run reports are written under
<output-dir>/greedy and <output-dir>/adrs, and two summary CSVs
(greedy_results.csv, adrs_results.csv) are written to <output-dir>.

Example
-------
    python scripts/run_batch.py --run-start 1 --run-end 25 \
        --greedy-strategies random spt lpt ema fopnr \
        --adrs-depths 1 2 3 4 5
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cluster_tool_scheduler import (  # noqa: E402
    load_spec,
    Scheduler,
    Validator,
    write_detailed_report,
    write_results_csv,
)

DEFAULT_DATA = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data",
    "data_newCH_Process.xlsx",
)

CSV_FIELDS = [
    "group", "strategy", "depth", "instance_index", "num_a", "num_b",
    "makespan", "runtime_seconds", "status", "error_count", "report_file",
]


def run_single_experiment(num_a, num_b, strategy, wip_limit, adrs_depth, random_seed,
                          verbose=False, quiet_validation=True):
    """Run one (num_a, num_b, strategy) experiment and return its artifacts."""
    t0 = time.time()
    scheduler = Scheduler(
        num_a,
        num_b,
        strategy=strategy,
        wip_limit=wip_limit,
        lookahead_depth=adrs_depth if strategy == "adrs" else 0,
        rollout_policies=("spt", "lpt", "ema", "fopnr"),
        random_seed=random_seed,
        verbose=verbose,
    )
    log, jobs = scheduler.run()
    elapsed = time.time() - t0
    validator = Validator(log, jobs)
    ok = validator.run_all(quiet=quiet_validation)
    status = "OK" if ok else f"FAIL({len(validator.errors)})"
    return {
        "scheduler": scheduler, "log": log, "jobs": jobs,
        "runtime": elapsed, "validator": validator, "status": status,
    }


def batch_report_name(strategy, depth, num_a, num_b):
    depth_part = f"_d{depth}" if strategy == "adrs" else ""
    return f"{strategy}{depth_part}_{num_a:02d}A_{num_b:02d}B_report.txt"


def parse_args():
    p = argparse.ArgumentParser(description="Run batch cluster-tool scheduling experiments.")
    p.add_argument("--data", default=os.environ.get("SCHEDULER_DATA_FILE", DEFAULT_DATA))
    p.add_argument("--run-start", type=int, default=1)
    p.add_argument("--run-end", type=int, default=25)
    p.add_argument("--greedy-strategies", nargs="*",
                   default=["random", "spt", "lpt", "ema", "fopnr"])
    p.add_argument("--adrs-depths", nargs="*", type=int, default=[1, 2, 3, 4, 5])
    p.add_argument("--wip-limit", type=int, default=3)
    p.add_argument("--random-seed", type=int, default=32)
    p.add_argument("--output-dir", default="outputs")
    return p.parse_args()


def main():
    args = parse_args()
    run_instances = list(range(args.run_start, args.run_end + 1))

    greedy_output_dir = os.path.join(args.output_dir, "greedy")
    adrs_output_dir = os.path.join(args.output_dir, "adrs")
    os.makedirs(greedy_output_dir, exist_ok=True)
    os.makedirs(adrs_output_dir, exist_ok=True)

    print(f"Loading data from: {args.data}")
    load_spec(args.data)

    greedy_rows, adrs_rows = [], []

    print(f"\n{'Group':<8} {'Config':<12} {'Method':<10} {'Depth':<5} "
          f"{'Makespan':>10} {'Status':>10} {'Time':>10}")
    print("-" * 74)

    # -------- greedy strategies --------
    for strategy in args.greedy_strategies:
        for i in run_instances:
            for num_a, num_b in ((i, i), (i, 0), (0, i)):
                if num_a == 0 and num_b == 0:
                    continue
                result = run_single_experiment(num_a, num_b, strategy,
                                               args.wip_limit, 0, args.random_seed)
                report_name = batch_report_name(strategy, 0, num_a, num_b)
                write_detailed_report(
                    os.path.join(greedy_output_dir, report_name),
                    strategy, 0, num_a, num_b,
                    result["scheduler"].t, result["runtime"], result["status"],
                    result["log"], result["jobs"], result["validator"].errors,
                )
                greedy_rows.append({
                    "group": "greedy", "strategy": strategy, "depth": 0,
                    "instance_index": i, "num_a": num_a, "num_b": num_b,
                    "makespan": f"{result['scheduler'].t:.2f}",
                    "runtime_seconds": f"{result['runtime']:.6f}",
                    "status": result["status"],
                    "error_count": len(result["validator"].errors),
                    "report_file": report_name,
                })
                print(f"{'greedy':<8} {f'{num_a}A+{num_b}B':<12} {strategy.upper():<10} {'-':<5} "
                      f"{result['scheduler'].t:>10.2f} {result['status']:>10} {result['runtime']:>10.3f}s")

    # -------- ADRS strategy --------
    for depth in args.adrs_depths:
        for i in run_instances:
            for num_a, num_b in ((i, i), (i, 0), (0, i)):
                if num_a == 0 and num_b == 0:
                    continue
                result = run_single_experiment(num_a, num_b, "adrs",
                                               args.wip_limit, depth, args.random_seed)
                report_name = batch_report_name("adrs", depth, num_a, num_b)
                write_detailed_report(
                    os.path.join(adrs_output_dir, report_name),
                    "adrs", depth, num_a, num_b,
                    result["scheduler"].t, result["runtime"], result["status"],
                    result["log"], result["jobs"], result["validator"].errors,
                )
                adrs_rows.append({
                    "group": "adrs", "strategy": "adrs", "depth": depth,
                    "instance_index": i, "num_a": num_a, "num_b": num_b,
                    "makespan": f"{result['scheduler'].t:.2f}",
                    "runtime_seconds": f"{result['runtime']:.6f}",
                    "status": result["status"],
                    "error_count": len(result["validator"].errors),
                    "report_file": report_name,
                })
                print(f"{'adrs':<8} {f'{num_a}A+{num_b}B':<12} {'ADRS':<10} {depth:<5} "
                      f"{result['scheduler'].t:>10.2f} {result['status']:>10} {result['runtime']:>10.3f}s")

    greedy_csv = os.path.join(args.output_dir, "greedy_results.csv")
    adrs_csv = os.path.join(args.output_dir, "adrs_results.csv")
    write_results_csv(greedy_csv, CSV_FIELDS, greedy_rows)
    write_results_csv(adrs_csv, CSV_FIELDS, adrs_rows)

    print(f"\nGreedy CSV written to: {greedy_csv}")
    print(f"ADRS CSV written to: {adrs_csv}")


if __name__ == "__main__":
    main()
