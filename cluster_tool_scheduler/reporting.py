"""
Text and CSV reporting for produced schedules.

These functions render a schedule (the per-job ``step_info`` and the flat
machine ``log``) into human-readable text tables, detailed run reports and
machine-readable CSV summaries. They do not touch the problem ``SPEC`` and
depend only on the machine naming in :mod:`cluster_tool_scheduler.config`.
"""

import csv
from collections import defaultdict

from .config import MACHINE_NAMES


def _entry_kind(entry):
    """Classify a log entry as a cleaning action, blocking/load meta, or operation."""
    if "clean" in entry.get("job", "").lower():
        return "cleaning"
    if entry.get("op", 0) == 0:
        return "meta"
    return "operation"


def _job_sort_key(job_id):
    """Sort key that orders job ids like A-1, A-2, ..., A-10 (numeric suffix)."""
    if "-" not in job_id:
        return (job_id, 0)
    prefix, suffix = job_id.split("-", 1)
    try:
        return (prefix, int(suffix))
    except ValueError:
        return (prefix, suffix)


def print_mip_format(jobs):
    """Print each job's committed steps in a compact MIP-comparison format."""
    for job in sorted(jobs, key=lambda item: item.id):
        parts = []
        for step_num in sorted(job.step_info):
            info = job.step_info[step_num]
            machine_name = MACHINE_NAMES.get(info["machine"], f"M{info['machine']}")
            parts.append(f"{info['desc']}: {machine_name}:{info['start']:.1f}")
        print(f"Job: {job.id}")
        print("\t\t".join(parts))
        print()


def render_job_schedule(jobs, makespan=None):
    """Render a per-job, per-step schedule as a text block."""
    lines = []
    if makespan is not None:
        lines.append(f"# Makespan: {makespan:.2f}")
        lines.append("")
    for job in sorted(jobs, key=lambda item: _job_sort_key(item.id)):
        lines.append(f"Job {job.id} (Type {job.type}):")
        for step_num in sorted(job.step_info):
            info = job.step_info[step_num]
            lines.append(
                f"  Step{step_num:2d}: op{info['op']:2d} ({info['desc']:<25s}) "
                f"M{info['machine']} [{info['start']:.2f} - {info['end']:.2f}] "
                f"dur={info['duration']:.2f}"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_machine_schedule(log, makespan=None):
    """Render a per-machine schedule (all operations/cleans/meta) as a text block."""
    machine_usage = defaultdict(list)
    for entry in log:
        machine_usage[entry["machine"]].append(entry)
    lines = []
    if makespan is not None:
        lines.append(f"# Makespan: {makespan:.2f}")
        lines.append("")
    for machine_id in sorted(machine_usage):
        machine_name = MACHINE_NAMES.get(machine_id, f"M{machine_id}")
        lines.append(f"Machine M{machine_id} ({machine_name}):")
        for entry in sorted(machine_usage[machine_id], key=lambda item: (item["start"], item["end"], item["job"])):
            kind = _entry_kind(entry)
            lines.append(
                f"  [{entry['start']:.2f} - {entry['end']:.2f}] "
                f"dur={entry['duration']:.2f} "
                f"job={entry['job']:<12s} step={entry['step']:>2d} op={entry['op']:>2d} "
                f"kind={kind:<9s} desc={entry['desc']}"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_schedule(filename, jobs, makespan):
    """Write the per-job schedule to ``filename``."""
    with open(filename, "w", encoding="utf-8") as handle:
        handle.write(render_job_schedule(jobs, makespan))


def write_machine_schedule(filename, log, makespan):
    """Write the per-machine schedule to ``filename``."""
    with open(filename, "w", encoding="utf-8") as handle:
        handle.write(render_machine_schedule(log, makespan))


def write_detailed_report(filename, strategy, depth, num_a, num_b, makespan, runtime, status, log, jobs, errors=None):
    """Write a full human-readable report (header + job- and machine-wise schedules)."""
    error_lines = list(errors or [])
    with open(filename, "w", encoding="utf-8") as handle:
        handle.write("Dual-Arm Cluster Tool Scheduler Report\n")
        handle.write("=" * 40 + "\n")
        handle.write(f"Method      : {strategy.upper()}\n")
        handle.write(f"ADRS depth  : {depth if strategy.lower() == 'adrs' else '-'}\n")
        handle.write(f"Instance    : {num_a}A + {num_b}B\n")
        handle.write(f"Makespan    : {makespan:.2f}\n")
        handle.write(f"Runtime (s) : {runtime:.6f}\n")
        handle.write(f"Status      : {status}\n")
        if error_lines:
            handle.write("Errors      :\n")
            for error in error_lines:
                handle.write(f"  - {error}\n")
        handle.write("\n")
        handle.write("Job-Wise Schedule\n")
        handle.write("-" * 40 + "\n")
        handle.write(render_job_schedule(jobs))
        handle.write("\n")
        handle.write("Machine-Wise Schedule\n")
        handle.write("-" * 40 + "\n")
        handle.write(render_machine_schedule(log))


def write_benchmark_summary(filename, results):
    """Write a compact strategy/makespan/status/runtime CSV for a single-run sweep."""
    with open(filename, "w", encoding="utf-8") as handle:
        handle.write("strategy,makespan,status,runtime_seconds\n")
        for result in results:
            handle.write(
                f"{result['strategy']},{result['makespan']:.2f},{result['status']},{result['runtime']:.6f}\n"
            )


def write_results_csv(filename, fieldnames, rows):
    """Write ``rows`` (list of dicts) to ``filename`` with the given ``fieldnames``."""
    with open(filename, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
