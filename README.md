# Dual-Arm Cluster Tool Scheduler

A phase-based heuristic scheduler for the **dual-arm single cluster tool
scheduling problem with mixed wafer types, shared process modules and periodic
cleaning constraints** (DACTSP-MW-SPM-CC) — a blocking variant of the flexible
job-shop scheduling problem (FJSP) that arises in semiconductor wafer
fabrication.

This repository accompanies the paper *"Automated scheduling of dual-arm
cluster tools for concurrent processing of mixed-wafers in semiconductor
manufacturing."* It provides a self-contained, dependency-light implementation
of the rule-based heuristics and the adaptive look-ahead heuristic evaluated in
the paper, together with a feasibility validator, text/CSV reporting and Gantt
plotting.

## Problem at a glance

A single cluster tool (SCT) processes two wafer types (**A** and **B**) drawn
from a cassette, through a wafer-positioning unit, two parallel load-locks, and
four process modules (PMA–PMD) served by a single-arm robot (R1) and a dual-arm
robot (R2). The tool operates under *blocking* (no intermediate buffers), robot
and machine capacity limits, and three PM cleaning rules:

- **Periodic cleaning** — a PM must be cleaned after a fixed number of wafers.
- **Process-dependent cleaning** — PMC/PMD must be cleaned when a type-A wafer
  follows a type-B wafer.
- **Idle-time cleaning** — a PM idle beyond a threshold must be cleaned before
  it next processes a type-A wafer.

The objective is to minimize the makespan.

## Supported heuristics

| Strategy | Description |
|----------|-------------|
| `spt`    | Shortest processing time first |
| `lpt`    | Longest processing time first |
| `ema`    | Earliest machine available (earliest candidate start) |
| `fopnr`  | Fewest operations remaining |
| `random` | Random tie-break within the top priority class (seeded) |
| `adrs`   | Adaptive dispatching-rule selection with look-ahead rollouts over the four rules above |

## Repository layout

```
dual-arm-cluster-tool-scheduling/
├── cluster_tool_scheduler/      # the Python package
│   ├── __init__.py              # public API
│   ├── config.py                # machines, cleaning parameters, phases, precedence
│   ├── scheduler.py             # instance loading, recipe logic, Scheduler, Validator
│   ├── reporting.py             # text + CSV schedule reports
│   └── plotting.py              # machine- and job-wise Gantt charts
├── scripts/
│   ├── run_single.py            # run one instance under one or more strategies
│   ├── run_batch.py             # run the full batch of experiments
│   └── validate_all.py          # feasibility sweep across strategies and sizes
├── examples/
│   └── quickstart.py            # minimal end-to-end example
├── data/
│   └── data_newCH_Process.xlsx  # instance workbook (wafer recipes for types A and B)
├── outputs/                     # generated reports / CSVs / figures (git-ignored)
├── requirements.txt
├── pyproject.toml
├── CITATION.cff
├── LICENSE
└── README.md
```

## Requirements & installation

- Python **3.8+**
- `pandas`, `openpyxl`, `matplotlib`
  (`openpyxl` is required because the instance data is read from an `.xlsx`
  workbook; `numpy` is installed automatically as a `pandas` dependency.)

```bash
# (recommended) create a virtual environment
python -m venv .venv
source .venv/bin/activate          # on Windows: .venv\Scripts\activate

# install dependencies
pip install -r requirements.txt

# optional: install the package itself (enables `import cluster_tool_scheduler`
# from anywhere without the scripts' path shim)
pip install -e .
```

No solver, GPU or other special software is required — the scheduler is pure
Python.

## Quick start

```bash
python examples/quickstart.py
```

Expected output (3 type-A + 3 type-B wafers):

```
SPT     3A+3B  makespan=  741.50  schedule=feasible
LPT     3A+3B  makespan=  701.50  schedule=feasible
EMA     3A+3B  makespan=  741.50  schedule=feasible
FOPNR   3A+3B  makespan=  987.20  schedule=feasible
RANDOM  3A+3B  makespan=  988.10  schedule=feasible
ADRS    3A+3B  makespan=  741.70  schedule=feasible
```

### Run a single instance

```bash
# compare several greedy rules on a 25A + 25B instance
python scripts/run_single.py --num-a 25 --num-b 25 \
    --strategies spt lpt ema fopnr random

# run ADRS with look-ahead depth 2
python scripts/run_single.py --num-a 25 --num-b 25 --strategies adrs --adrs-depth 2
```

This prints a summary table, writes a benchmark CSV, and exports a detailed
text schedule plus machine- and job-wise Gantt charts (PNG) to `outputs/` for
the chosen `--detail-strategy` (the first strategy by default).

### Run the full batch of experiments

```bash
python scripts/run_batch.py --run-start 1 --run-end 25 \
    --greedy-strategies random spt lpt ema fopnr \
    --adrs-depths 1 2 3 4 5
```

For every instance size *i* this runs the configurations *(i A + i B)*,
*(i A + 0 B)* and *(0 A + i B)*. Per-run reports are written under
`outputs/greedy/` and `outputs/adrs/`, and two summary CSVs
(`greedy_results.csv`, `adrs_results.csv`) are written to `outputs/`.

### Check feasibility across the grid

```bash
python scripts/validate_all.py --run-start 1 --run-end 25
```

Reports, per strategy, how many produced schedules pass the full feasibility
check and the category of any violation.

## Programmatic use

```python
from cluster_tool_scheduler import load_spec, Scheduler, Validator

load_spec("data/data_newCH_Process.xlsx")

sched = Scheduler(num_a=5, num_b=5, strategy="spt", wip_limit=3)
log, jobs = sched.run()
makespan = sched.t

ok = Validator(log, jobs).run_all(quiet=True)   # True if the schedule is feasible
```

## Instance data format

Each instance is an Excel workbook with two sheets, **`A`** and **`B`**, one per
wafer type. Each row is one operation with these columns:

| Column | Meaning |
|--------|---------|
| `Step` | Recipe step number (steps may offer several alternative operations) |
| `Operation` | Operation index |
| `Description` | Human-readable operation description |
| `Eligible machines id 1` | First eligible machine id (0 = robot R1 move) |
| `Eligible machines time(s) 1` | Processing/transfer time on that machine (s) |
| `Eligible machines id 2` | Second eligible machine id (optional) |
| `Eligible machines time(s) 2` | Processing time on the alternative machine (optional) |

Machine ids map to physical stations as documented in `config.py`
(0 = R1, 1 = aligner/WPU, 2–3 = load-locks, 4–5 = R2 blades, 6–9 = PMA–PMD).

## Configuration

Problem parameters live in `cluster_tool_scheduler/config.py`, including the
cleaning rules:

- `PM_CLEAN_LIMITS` — wafers between periodic cleans, per PM.
- `PM_PERIODIC_CLEAN_SECONDS`, `PM_PROCESS_CLEAN_SECONDS`, `PM_IDLE_CLEAN_SECONDS`
  — cleaning durations.
- `PM_IDLE_GAP_THRESHOLD_SECONDS` — idle threshold that triggers an idle clean.

The shipped values correspond to the instance in
`data/data_newCH_Process.xlsx`. `config.py` documents the alternative values and
how to switch them.

## Outputs

Running the scripts writes to `outputs/` (git-ignored):

- `*_benchmark.csv` / `greedy_results.csv` / `adrs_results.csv` — makespan,
  feasibility status and runtime per run.
- `*_job_schedule.txt` / `*_machine_schedule.txt` — detailed schedules.
- `*_job_gantt.png` / `*_machine_gantt.png` — Gantt charts.

Every run is validated; the `status` column is `OK` for a feasible schedule or
`FAIL(n)` with `n` violations otherwise. Use `scripts/validate_all.py` to audit
feasibility across the whole grid.

## Citation

If you use this code, please cite the accompanying paper (see `CITATION.cff`).

## License

Released under the MIT License — see `LICENSE`.
