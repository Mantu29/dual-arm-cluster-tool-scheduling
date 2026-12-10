"""
Gantt-chart plotting for produced schedules.

``plot_machine_gantt`` draws one row per machine (operations coloured by wafer
type, plus cleaning and blocking/load meta bars); ``plot_job_gantt`` draws one
row per job (bars coloured by machine). ``export_detail_outputs`` writes the
text schedules and both charts for a single run. Matplotlib uses the
non-interactive "Agg" backend so the module works headless.
"""

import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

from .config import MACHINE_NAMES
from .reporting import write_schedule, write_machine_schedule, _entry_kind, _job_sort_key


def plot_machine_gantt(filename, log, makespan, title):
    """Save a machine-wise Gantt chart of ``log`` to ``filename``."""
    machine_ids = sorted({entry["machine"] for entry in log})
    y_positions = {machine_id: idx for idx, machine_id in enumerate(machine_ids)}
    fig_height = max(6.0, 0.7 * len(machine_ids) + 2.0)
    fig, ax = plt.subplots(figsize=(16, fig_height))
    colors = {
        ("operation", "A"): "#4C78A8",
        ("operation", "B"): "#F58518",
        ("cleaning", None): "#666666",
        ("meta", None): "#C7C7C7",
    }
    label_threshold = max(40.0, makespan / 20.0)
    for entry in sorted(log, key=lambda item: (item["start"], item["end"], item["machine"])):
        kind = _entry_kind(entry)
        job_name = entry.get("job", "")
        job_type = job_name.split("-")[0] if "-" in job_name and kind == "operation" else None
        color = colors.get((kind, job_type), colors.get((kind, None), "#999999"))
        hatch = "//" if kind == "meta" else None
        y = y_positions[entry["machine"]]
        ax.barh(
            y=y,
            width=entry["duration"],
            left=entry["start"],
            height=0.72,
            color=color,
            edgecolor="black",
            linewidth=0.6,
            hatch=hatch,
            alpha=0.95 if kind == "operation" else 0.85,
        )
        if kind == "operation" and entry["duration"] >= label_threshold:
            ax.text(
                entry["start"] + entry["duration"] / 2.0,
                y,
                f"{entry['job']} s{entry['step']}",
                ha="center",
                va="center",
                fontsize=7,
                color="white",
                clip_on=True,
            )
    ax.set_yticks([y_positions[machine_id] for machine_id in machine_ids])
    ax.set_yticklabels([f"M{machine_id} {MACHINE_NAMES.get(machine_id, '')}".strip() for machine_id in machine_ids])
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Machine")
    ax.set_title(title)
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    ax.set_xlim(0, max(makespan, max((entry["end"] for entry in log), default=0.0)))
    legend_handles = [
        Patch(facecolor="#4C78A8", edgecolor="black", label="Job A operations"),
        Patch(facecolor="#F58518", edgecolor="black", label="Job B operations"),
        Patch(facecolor="#666666", edgecolor="black", label="Cleaning"),
        Patch(facecolor="#C7C7C7", edgecolor="black", hatch="//", label="Blocking / load meta"),
    ]
    ax.legend(handles=legend_handles, loc="upper right")
    fig.tight_layout()
    fig.savefig(filename, dpi=200, bbox_inches="tight")
    plt.close(fig)


def plot_job_gantt(filename, jobs, makespan, title):
    """Save a job-wise Gantt chart of ``jobs`` to ``filename``."""
    sorted_jobs = sorted(jobs, key=lambda item: _job_sort_key(item.id))
    y_positions = {job.id: idx for idx, job in enumerate(sorted_jobs)}
    used_machines = sorted({info["machine"] for job in sorted_jobs for info in job.step_info.values()})
    cmap = plt.get_cmap("tab10")
    machine_colors = {machine_id: cmap(machine_id % 10) for machine_id in used_machines}
    fig_height = max(8.0, 0.35 * len(sorted_jobs) + 2.0)
    fig, ax = plt.subplots(figsize=(18, fig_height))
    label_threshold = max(25.0, makespan / 30.0)
    for job in sorted_jobs:
        y = y_positions[job.id]
        for step_num, info in sorted(job.step_info.items()):
            color = machine_colors[info["machine"]]
            ax.barh(
                y=y,
                width=info["duration"],
                left=info["start"],
                height=0.72,
                color=color,
                edgecolor="black",
                linewidth=0.5,
            )
            if info["duration"] >= label_threshold:
                ax.text(
                    info["start"] + info["duration"] / 2.0,
                    y,
                    f"s{step_num}",
                    ha="center",
                    va="center",
                    fontsize=6,
                    color="white",
                    clip_on=True,
                )
    ax.set_yticks([y_positions[job.id] for job in sorted_jobs])
    ax.set_yticklabels([job.id for job in sorted_jobs])
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Job")
    ax.set_title(title)
    ax.grid(axis="x", linestyle="--", alpha=0.35)
    ax.set_xlim(0, makespan)
    legend_handles = [
        Patch(facecolor=machine_colors[machine_id], edgecolor="black", label=f"M{machine_id} {MACHINE_NAMES.get(machine_id, '')}".strip())
        for machine_id in used_machines
    ]
    ax.legend(handles=legend_handles, loc="upper right", ncol=2)
    fig.tight_layout()
    fig.savefig(filename, dpi=200, bbox_inches="tight")
    plt.close(fig)


def export_detail_outputs(output_dir, strategy, num_a, num_b, log, jobs, makespan):
    """Write both text schedules and both Gantt charts for one run; return their paths."""
    prefix = f"{num_a}A_{num_b}B_{strategy.lower()}"
    job_schedule_path = os.path.join(output_dir, f"{prefix}_job_schedule.txt")
    machine_schedule_path = os.path.join(output_dir, f"{prefix}_machine_schedule.txt")
    machine_gantt_path = os.path.join(output_dir, f"{prefix}_machine_gantt.png")
    job_gantt_path = os.path.join(output_dir, f"{prefix}_job_gantt.png")
    write_schedule(job_schedule_path, jobs, makespan)
    write_machine_schedule(machine_schedule_path, log, makespan)
    plot_machine_gantt(
        machine_gantt_path,
        log,
        makespan,
        title=f"Machine Gantt | {strategy.upper()} | {num_a}A + {num_b}B | Makespan {makespan:.2f}",
    )
    plot_job_gantt(
        job_gantt_path,
        jobs,
        makespan,
        title=f"Job Gantt | {strategy.upper()} | {num_a}A + {num_b}B | Makespan {makespan:.2f}",
    )
    return {
        "job_schedule": job_schedule_path,
        "machine_schedule": machine_schedule_path,
        "machine_gantt": machine_gantt_path,
        "job_gantt": job_gantt_path,
    }
