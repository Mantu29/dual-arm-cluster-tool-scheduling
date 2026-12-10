"""
cluster_tool_scheduler
======================

Phase-based heuristic scheduler for the dual-arm single cluster tool scheduling
problem with mixed wafer types, shared process modules and periodic cleaning
constraints (DACTSP-MW-SPM-CC) -- a blocking variant of the flexible job-shop
scheduling problem.

Typical use
-----------
    from cluster_tool_scheduler import load_spec, Scheduler, Validator

    load_spec("data/data_newCH_Process.xlsx")
    sched = Scheduler(num_a=5, num_b=5, strategy="spt", wip_limit=3)
    log, jobs = sched.run()
    makespan = sched.t
    ok = Validator(log, jobs).run_all(quiet=True)

Supported dispatching strategies: random, spt, lpt, ema, fopnr, adrs.
"""

from . import config
from .scheduler import (
    SPEC,
    load_operations,
    load_spec,
    get_op_time,
    get_step_options,
    MachineTracker,
    Job,
    Event,
    Scheduler,
    Validator,
)
from .reporting import (
    print_mip_format,
    render_job_schedule,
    render_machine_schedule,
    write_schedule,
    write_machine_schedule,
    write_detailed_report,
    write_benchmark_summary,
    write_results_csv,
)
from .plotting import plot_machine_gantt, plot_job_gantt, export_detail_outputs

__all__ = [
    "config",
    "SPEC",
    "load_operations",
    "load_spec",
    "get_op_time",
    "get_step_options",
    "MachineTracker",
    "Job",
    "Event",
    "Scheduler",
    "Validator",
    "print_mip_format",
    "render_job_schedule",
    "render_machine_schedule",
    "write_schedule",
    "write_machine_schedule",
    "write_detailed_report",
    "write_benchmark_summary",
    "write_results_csv",
    "plot_machine_gantt",
    "plot_job_gantt",
    "export_detail_outputs",
]

__version__ = "1.0.0"
