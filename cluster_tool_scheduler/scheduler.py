"""
Core scheduling engine for the dual-arm single cluster tool (SCT).

This module contains everything that defines or consumes the problem
specification (``SPEC``):

  * instance loading from the Excel workbook (``load_spec``),
  * the recipe "decision tree" that resolves, for a job in a given state,
    which operation/machine/duration applies at each step (``get_step_options``),
  * the discrete-event scheduler itself (``Scheduler``) with its phase-based
    blocking-transfer planning and the supported dispatching heuristics
    (RANDOM / SPT / LPT / EMA / FOPNR / ADRS), and
  * the feasibility checker (``Validator``).

The scheduler models the blocking flexible job-shop variant DACTSP-MW-SPM-CC:
a dual-arm cluster tool processing two mixed wafer types (A and B) across
shared process modules with periodic, process-dependent and idle-time cleaning
constraints, under wafer-residency (no-buffer / blocking) behaviour.

The algorithmic logic in this module is intentionally kept byte-for-byte
equivalent to the research code used to produce the paper's results; only
problem constants have been factored out into ``config.py`` and comments have
been added. Changing a numeric literal here changes reported results.
"""

import copy
import heapq
import random
from collections import defaultdict

import pandas as pd

from .config import (
    PM_MACHINES,
    PMCD_MACHINES,
    PM_CLEAN_LIMITS,
    SUPPORTED_STRATEGIES,
    PHASE_COUNT,
    ROUGH_PHASE_WORK,
    PRECEDENCE,
    PM_PERIODIC_CLEAN_SECONDS,
    PM_PROCESS_CLEAN_SECONDS,
    PM_IDLE_CLEAN_SECONDS,
    PM_IDLE_GAP_THRESHOLD_SECONDS,
    FULL_CLEAN_MIN_SECONDS,
)

# Populated by ``load_spec``. Maps job type -> {"steps", "ops", "num_steps"}.
SPEC = {}


# =========================================================================== #
# Instance loading                                                            #
# =========================================================================== #
def load_operations(file_path, sheet_name):
    """Read one wafer-type sheet from the instance workbook.

    Returns ``(step_ops, op_info, num_steps)`` where ``step_ops`` maps a step
    number to the list of operation numbers available at that step, ``op_info``
    maps an operation number to its description and eligible (machine, time)
    options, and ``num_steps`` is the highest step number.
    """
    df = pd.read_excel(file_path, sheet_name=sheet_name)
    step_ops = {}
    op_info = {}
    for _, row in df.iterrows():
        if pd.isna(row["Operation"]):
            continue
        step_num = int(row["Step"])
        op_num = int(row["Operation"])
        desc = row["Description"]
        options = []
        if pd.notna(row.get("Eligible machines id 1", None)):
            options.append(
                (
                    int(row["Eligible machines id 1"]),
                    float(row["Eligible machines time(s) 1"]),
                )
            )
        elif pd.notna(row.get("Eligible machines time(s) 1", None)):
            options.append((0, float(row["Eligible machines time(s) 1"])))
        if pd.notna(row.get("Eligible machines id 2", None)):
            options.append(
                (
                    int(row["Eligible machines id 2"]),
                    float(row["Eligible machines time(s) 2"]),
                )
            )
        op_info[op_num] = {"desc": desc, "options": options}
        step_ops.setdefault(step_num, []).append(op_num)
    return step_ops, op_info, max(step_ops.keys())


def load_spec(file_path):
    """Load wafer-type recipes A and B from ``file_path`` into the global SPEC."""
    global SPEC
    steps_a, ops_a, num_steps_a = load_operations(file_path, "A")
    steps_b, ops_b, num_steps_b = load_operations(file_path, "B")
    SPEC = {
        "A": {"steps": steps_a, "ops": ops_a, "num_steps": num_steps_a},
        "B": {"steps": steps_b, "ops": ops_b, "num_steps": num_steps_b},
    }
    return SPEC


def get_op_time(ops, op_num, machine_id):
    """Processing time of ``op_num`` on ``machine_id`` (or None if ineligible)."""
    for machine, duration in ops[op_num]["options"]:
        if machine == machine_id:
            return duration
    return None


# =========================================================================== #
# Recipe decision tree                                                         #
# =========================================================================== #
# In this FJSP variant a recipe step may carry several candidate operations and
# the valid choice depends on earlier choices (which load-lock, which blade,
# which PM). ``get_step_options`` resolves the eligible (op, machine, duration)
# tuples for a step given the choices already made for the job.
def get_step_options(job_type, step_num, prev_choices, ops):
    """Return the eligible ``(op, machine, duration)`` tuples for a step."""
    step_ops = SPEC[job_type]["steps"]
    if job_type == "A":
        return _options_a(step_num, prev_choices, ops, step_ops)
    return _options_b(step_num, prev_choices, ops, step_ops)


def _options_a(s, ch, ops, step_ops):
    """Recipe decision tree for wafer type A (see Table 2, left, in the paper)."""
    if s in (1, 2, 3, 4, 19):
        op = step_ops[s][0]
        machine, duration = ops[op]["options"][0]
        return [(op, machine, duration)]
    if s == 5:
        op = step_ops[s][0]
        return [(op, machine, duration) for machine, duration in ops[op]["options"]]
    if s == 6:
        ll = ch[5][1]
        op = 6 if ll == 2 else 7
        return [(op, 0, get_op_time(ops, op, 0))]
    if s == 7:
        ll = ch[5][1]
        op = step_ops[s][0]
        return [(op, ll, get_op_time(ops, op, ll))]
    if s == 8:
        ll = ch[5][1]
        op = 9 if ll == 2 else 10
        return [(op, machine, duration) for machine, duration in ops[op]["options"]]
    if s == 9:
        blade = ch[8][1]
        return [(op, blade, get_op_time(ops, op, blade)) for op in step_ops[s]]
    if s == 10:
        prev_op = ch[9][0]
        op = step_ops[s][0]
        pm = 6 if prev_op == 11 else 7
        return [(op, pm, get_op_time(ops, op, pm))]
    if s == 11:
        pm = ch[10][1]
        op = 14 if pm == 6 else 15
        return [(op, machine, duration) for machine, duration in ops[op]["options"]]
    if s == 12:
        blade = ch[11][1]
        return [(op, blade, get_op_time(ops, op, blade)) for op in step_ops[s]]
    if s == 13:
        prev_op = ch[12][0]
        op = step_ops[s][0]
        pm = 8 if prev_op == 16 else 9
        return [(op, pm, get_op_time(ops, op, pm))]
    if s == 14:
        pm = ch[13][1]
        op = 19 if pm == 8 else 20
        return [(op, machine, duration) for machine, duration in ops[op]["options"]]
    if s == 15:
        op = step_ops[s][0]
        return [(op, machine, duration) for machine, duration in ops[op]["options"]]
    if s == 16:
        ll = ch[15][1]
        blade = ch[14][1]
        op = 22 if ll == 2 else 23
        return [(op, blade, get_op_time(ops, op, blade))]
    if s == 17:
        ll = ch[15][1]
        op = step_ops[s][0]
        return [(op, ll, get_op_time(ops, op, ll))]
    if s == 18:
        ll = ch[15][1]
        op = 25 if ll == 2 else 26
        return [(op, 0, get_op_time(ops, op, 0))]
    return []


def _options_b(s, ch, ops, step_ops):
    """Recipe decision tree for wafer type B (see Table 2, right, in the paper)."""
    if s in (1, 2, 3, 4, 16):
        op = step_ops[s][0]
        machine, duration = ops[op]["options"][0]
        return [(op, machine, duration)]
    if s == 5:
        op = step_ops[s][0]
        return [(op, machine, duration) for machine, duration in ops[op]["options"]]
    if s == 6:
        ll = ch[5][1]
        op = 6 if ll == 2 else 7
        return [(op, 0, get_op_time(ops, op, 0))]
    if s == 7:
        ll = ch[5][1]
        op = step_ops[s][0]
        return [(op, ll, get_op_time(ops, op, ll))]
    if s == 8:
        ll = ch[5][1]
        op = 9 if ll == 2 else 10
        return [(op, machine, duration) for machine, duration in ops[op]["options"]]
    if s == 9:
        blade = ch[8][1]
        return [(op, blade, get_op_time(ops, op, blade)) for op in step_ops[s]]
    if s == 10:
        prev_op = ch[9][0]
        op = step_ops[s][0]
        pm = 8 if prev_op == 11 else 9
        return [(op, pm, get_op_time(ops, op, pm))]
    if s == 11:
        pm = ch[10][1]
        op = 14 if pm == 8 else 15
        return [(op, machine, duration) for machine, duration in ops[op]["options"]]
    if s == 12:
        op = step_ops[s][0]
        return [(op, machine, duration) for machine, duration in ops[op]["options"]]
    if s == 13:
        ll = ch[12][1]
        blade = ch[11][1]
        op = 17 if ll == 2 else 18
        return [(op, blade, get_op_time(ops, op, blade))]
    if s == 14:
        ll = ch[12][1]
        op = step_ops[s][0]
        return [(op, ll, get_op_time(ops, op, ll))]
    if s == 15:
        ll = ch[12][1]
        op = 20 if ll == 2 else 21
        return [(op, 0, get_op_time(ops, op, 0))]
    return []


# =========================================================================== #
# Supporting data structures                                                  #
# =========================================================================== #
class MachineTracker:
    """Tracks booked busy intervals per machine and finds earliest free slots."""

    def __init__(self):
        self.intervals = defaultdict(list)

    def book(self, machine_id, start, end):
        """Record a busy interval ``[start, end)`` on ``machine_id``."""
        self.intervals[machine_id].append((start, end))
        self.intervals[machine_id].sort()

    def earliest_start(self, machine_id, duration, earliest):
        """Earliest time >= ``earliest`` at which ``machine_id`` is free for ``duration``."""
        t = earliest
        eps = 1e-9
        for _ in range(20000):
            end = t + duration
            conflict = False
            for busy_start, busy_end in self.intervals[machine_id]:
                if t < busy_end - eps and end > busy_start + eps:
                    t = busy_end
                    conflict = True
                    break
            if not conflict:
                return round(t, 9)
        return round(t, 9)


class Job:
    """A single wafer job progressing through its recipe phases."""

    def __init__(self, job_id, job_type):
        self.id = job_id
        self.type = job_type
        self.phase = 0
        self.status = "WAITING"
        self.step_info = {}
        self.wait_since = 0.0

    def is_completed(self):
        return self.phase >= PHASE_COUNT[self.type]

    def choices(self):
        """Return ``{step: (op, machine)}`` for all steps already committed."""
        return {step: (info["op"], info["machine"]) for step, info in self.step_info.items()}


class Event:
    """A discrete event on the scheduler's event queue (currently COMPLETE only)."""

    def __init__(self, time, event_type, data):
        self.time = time
        self.event_type = event_type
        self.data = data

    def __lt__(self, other):
        return self.time < other.time


# =========================================================================== #
# Scheduler                                                                   #
# =========================================================================== #
class Scheduler:
    """Phase-based discrete-event scheduler for the blocking cluster-tool FJSP.

    Parameters
    ----------
    num_a, num_b : int
        Number of type-A and type-B wafers in the instance.
    strategy : str
        Dispatching heuristic: one of ``SUPPORTED_STRATEGIES``.
    wip_limit : int
        Maximum number of jobs released into the tool concurrently.
    lookahead_depth : int
        ADRS rollout depth (ignored by greedy strategies).
    rollout_policies : tuple[str]
        Policies averaged over in the ADRS rollout.
    random_seed : int
        Seed for the RANDOM strategy's tie-breaking.
    verbose : bool
        Print per-dispatch tracing.
    """

    def __init__(
        self,
        num_a,
        num_b,
        strategy="spt",
        wip_limit=3,
        lookahead_depth=2,
        rollout_policies=None,
        random_seed=42,
        verbose=False,
    ):
        self.strategy = strategy.lower()
        if self.strategy not in SUPPORTED_STRATEGIES:
            allowed = ", ".join(sorted(SUPPORTED_STRATEGIES))
            raise ValueError(f"Scheduler supports only: {allowed}")
        self.wip_limit = wip_limit
        self.lookahead_depth = max(0, int(lookahead_depth))
        self.rollout_policies = tuple(rollout_policies or ("spt", "lpt", "ema", "fopnr"))
        self.random_seed = random_seed
        self.rng = random.Random(random_seed)
        self.verbose = verbose
        self.mt = MachineTracker()
        self.jobs = [Job(f"A-{i+1}", "A") for i in range(num_a)]
        self.jobs += [Job(f"B-{i+1}", "B") for i in range(num_b)]
        self.eq = []
        self.t = 0.0
        self.log = []
        self.source_holds = {}
        self.focus_job_id = None

    # ---- lookups ---------------------------------------------------------- #
    def _job_by_id(self, job_id):
        return next((job for job in self.jobs if job.id == job_id), None)

    def _hold_for_job(self, job):
        """Return ``(machine_id, hold_info)`` where this job is currently held."""
        for machine_id, info in self.source_holds.items():
            if info["job_id"] == job.id:
                return machine_id, info
        return None, None

    def _machine_blocked_by_other(self, machine_id, job_id):
        return machine_id in self.source_holds and self.source_holds[machine_id]["job_id"] != job_id

    def _remaining_work(self, job):
        return sum(ROUGH_PHASE_WORK[job.type][job.phase:])

    # ---- record builders -------------------------------------------------- #
    def _make_step_record(self, job_type, step_num, op_num, machine_id, start, end):
        return {
            "op": op_num,
            "machine": machine_id,
            "start": start,
            "end": end,
            "duration": end - start,
            "desc": SPEC[job_type]["ops"][op_num]["desc"],
        }

    def _make_log_entry(self, job_name, step_num, op_num, machine_id, start, end, desc):
        return {
            "job": job_name,
            "step": step_num,
            "op": op_num,
            "machine": machine_id,
            "start": start,
            "end": end,
            "duration": end - start,
            "desc": desc,
        }

    # ---- cleaning logic --------------------------------------------------- #
    def _pm_timeline(self, pm):
        """Ordered processing/cleaning events already logged on process module ``pm``."""
        timeline = []
        for entry in self.log:
            if entry["machine"] != pm:
                continue
            job_name = entry.get("job", "")
            is_clean = "clean" in job_name.lower()
            if entry["op"] == 0 and not is_clean:
                continue
            job_type = job_name.split("-")[0] if "-" in job_name and not is_clean else None
            timeline.append(
                {
                    "start": entry["start"],
                    "end": entry["end"],
                    "duration": entry["duration"],
                    "is_clean": is_clean,
                    "job_type": job_type,
                    "job": job_name,
                }
            )
        timeline.sort(key=lambda x: x["start"])
        return timeline

    def _cleaning_actions(self, job_type, pm, put_start_hint):
        """Cleaning actions required on ``pm`` before processing a ``job_type`` wafer.

        Returns a list of ``(name, duration)`` cleaning actions covering the
        periodic, process-dependent and idle-time cleaning constraints.
        """
        timeline = self._pm_timeline(pm)
        actions = []

        # Periodic cleaning: after PM_CLEAN_LIMITS[pm] wafers since the last clean.
        wafers = 0
        for entry in timeline:
            wafers = 0 if entry["is_clean"] else wafers + 1
        if wafers >= PM_CLEAN_LIMITS.get(pm, 999):
            actions.append((f"J_clean_M{pm}", PM_PERIODIC_CLEAN_SECONDS))

        # Process-dependent cleaning: on PMC/PMD, a type-A wafer after a type-B
        # wafer (with no intervening full clean) requires a 300s clean.
        if pm in PMCD_MACHINES and job_type == "A":
            last_type = None
            for entry in reversed(timeline):
                if entry["is_clean"] and entry["duration"] >= FULL_CLEAN_MIN_SECONDS:
                    last_type = None
                    break
                if not entry["is_clean"] and entry["job_type"]:
                    last_type = entry["job_type"]
                    break
            if last_type == "B":
                actions.append((f"process_clean_M{pm}", PM_PROCESS_CLEAN_SECONDS))

        # Idle-time cleaning: if the PM has been idle beyond the threshold before
        # a type-A wafer, a 300s clean is required (unless a process clean covers it).
        if job_type == "A" and timeline:
            gap = put_start_hint - timeline[-1]["end"]
            if gap > PM_IDLE_GAP_THRESHOLD_SECONDS and not any(
                name.startswith("process_clean") for name, _ in actions
            ):
                actions.append((f"idle_clean_M{pm}", PM_IDLE_CLEAN_SECONDS))
        return actions

    # ---- WIP / release gating --------------------------------------------- #
    def _release_source_hold(self, machine_id, job_id):
        if machine_id in self.source_holds and self.source_holds[machine_id]["job_id"] == job_id:
            del self.source_holds[machine_id]

    def _active_job_count(self):
        count = 0
        for job in self.jobs:
            if job.is_completed():
                continue
            if job.phase > 0 or job.status == "IN_PROGRESS":
                count += 1
        return count

    def _can_release_new_job(self):
        return self._active_job_count() < self.wip_limit and not self.source_holds

    # ---- candidate priority ----------------------------------------------- #
    def _priority_class(self, candidate):
        """Lower class = higher dispatch priority (finish-first, then focus job)."""
        final_phase = PHASE_COUNT[candidate["job"].type] - 1
        if candidate["phase"] == final_phase:
            return 1
        if candidate["phase"] > 0 and candidate["job"].id == self.focus_job_id:
            return 2
        if candidate["phase"] > 0:
            return 3
        return 4

    def _candidate_age(self, candidate):
        wait_since = candidate["job"].wait_since
        if wait_since is None:
            return 0.0
        return max(0.0, self.t - wait_since)

    def _operations_remaining(self, job):
        return SPEC[job.type]["num_steps"] - len(job.step_info)

    def _strategy_key(self, candidate, strategy=None):
        """Sort key implementing the dispatching rule (smaller = dispatched first)."""
        strategy = (strategy or self.strategy).lower()
        base = (self._priority_class(candidate),)
        if strategy == "spt":
            rule = (
                candidate["duration"],
                candidate["end"],
                candidate["start"],
            )
        elif strategy == "lpt":
            rule = (
                -candidate["duration"],
                candidate["end"],
                candidate["start"],
            )
        elif strategy == "ema":
            rule = (
                candidate["start"],
                candidate["end"],
                candidate["duration"],
            )
        elif strategy == "fopnr":
            rule = (
                self._operations_remaining(candidate["job"]),
                candidate["start"],
                candidate["duration"],
            )
        else:
            rule = (
                candidate["start"],
                candidate["end"],
                candidate["start"],
            )
        return base + rule + (
            -candidate["remaining"],
            -self._candidate_age(candidate),
            candidate["job"].id,
        )

    def _pick_candidate_random(self, candidates):
        if not candidates:
            return None
        best_class = min(self._priority_class(candidate) for candidate in candidates)
        top = [candidate for candidate in candidates if self._priority_class(candidate) == best_class]
        ordered = sorted(top, key=lambda candidate: self._strategy_key(candidate, "spt"))
        return ordered[self.rng.randrange(len(ordered))]

    # ---- ADRS (adaptive dispatching-rule selection) ----------------------- #
    def _candidate_signature(self, candidate):
        """Identity of a candidate (job, phase, committed steps) across sim copies."""
        steps = tuple(
            sorted(
                (step_num, info["op"], info["machine"])
                for step_num, info in candidate["step_records"].items()
            )
        )
        return (candidate["job"].id, candidate["phase"], steps)

    def _state_score(self):
        """Scalar state evaluation used to rank ADRS rollouts (lower is better)."""
        remaining_sum = sum(self._remaining_work(job) for job in self.jobs if not job.is_completed())
        max_remaining = max((self._remaining_work(job) for job in self.jobs if not job.is_completed()), default=0.0)
        blocked = len(self.source_holds)
        active = self._active_job_count()
        return self.t + max_remaining + (remaining_sum / max(1, self.wip_limit)) + 25.0 * blocked + 5.0 * active

    def _settle_events(self):
        """Pop and apply all events due at or before the current time."""
        eps = 1e-9
        while self.eq and self.eq[0].time <= self.t + eps:
            event = heapq.heappop(self.eq)
            self.t = event.time
            if event.event_type == "COMPLETE":
                self._process_completion(event.data)

    def _dispatch_one(self, strategy):
        """Advance one greedy dispatch under ``strategy`` (used inside rollouts)."""
        eps = 1e-9
        while True:
            self._settle_events()
            candidates = self._enumerate_candidates()
            ready = [candidate for candidate in candidates if candidate["start"] <= self.t + eps]
            if ready:
                chosen = min(ready, key=lambda candidate: self._strategy_key(candidate, strategy))
                self._apply_candidate(chosen)
                return True
            if not self._advance_time():
                return False

    def _simulate_n_dispatches(self, depth, strategy):
        for _ in range(depth):
            if not self._dispatch_one(strategy):
                break
        return self._state_score()

    def _pick_candidate_adrs(self, candidates):
        """Choose a candidate by rolling out each rollout policy and averaging scores."""
        if not candidates:
            return None
        best_class = min(self._priority_class(candidate) for candidate in candidates)
        top = [candidate for candidate in candidates if self._priority_class(candidate) == best_class]
        if len(top) == 1:
            return top[0]
        best_candidate = None
        best_score = float("inf")
        best_tiebreak = None
        for candidate in top:
            signature = self._candidate_signature(candidate)
            scores = []
            for rollout in self.rollout_policies:
                sim = copy.deepcopy(self)
                sim.strategy = rollout
                sim._settle_events()
                sim_candidates = sim._enumerate_candidates()
                sim_ready = [item for item in sim_candidates if item["start"] <= sim.t + 1e-9]
                match = next((item for item in sim_ready if sim._candidate_signature(item) == signature), None)
                if match is None:
                    continue
                sim._apply_candidate(match)
                score = sim._simulate_n_dispatches(self.lookahead_depth, rollout)
                scores.append(score)
            if not scores:
                continue
            avg_score = sum(scores) / len(scores)
            tiebreak = self._strategy_key(candidate, "spt")
            if avg_score < best_score or (
                abs(avg_score - best_score) <= 1e-9 and (best_tiebreak is None or tiebreak < best_tiebreak)
            ):
                best_score = avg_score
                best_tiebreak = tiebreak
                best_candidate = candidate
        return best_candidate if best_candidate is not None else min(top, key=lambda candidate: self._strategy_key(candidate, "spt"))

    # ---- future-booking guards -------------------------------------------- #
    def _has_future_booking(self, machine_id, time_point):
        eps = 1e-9
        for start, end in self.mt.intervals[machine_id]:
            if end > time_point + eps:
                return True
            if start >= time_point - eps:
                return True
        return False

    def _has_future_hold_event(self, machine_id, time_point, job_id=None):
        eps = 1e-9
        for event in self.eq:
            if event.event_type != "COMPLETE":
                continue
            next_hold = event.data.get("next_hold")
            if not next_hold:
                continue
            if next_hold["machine"] != machine_id:
                continue
            if job_id is not None and event.data.get("job_id") == job_id:
                continue
            if event.time >= time_point - eps:
                return True
        return False

    # ---- blocking-transfer planners --------------------------------------- #
    def _plan_transfer_to_destination(
        self,
        job,
        source_machine,
        source_ready,
        transfer_machine,
        get_step,
        get_op,
        get_duration,
        put_step,
        put_op,
        put_duration,
        dest_machine,
        pre_step=None,
        pre_op=None,
        pre_duration=0.0,
        post_step=None,
        post_op=None,
        post_duration=0.0,
        clean_actions=None,
        next_hold_step=None,
    ):
        """Plan a blocking get/transfer/put bundle into a destination machine.

        Iteratively aligns the transfer-robot pickup, any destination-side
        cleaning/pre operation, the put, and an optional post operation so that
        the wafer is never buffered (blocking). Returns a candidate dict or None
        if no consistent, non-conflicting plan exists.
        """
        if self._machine_blocked_by_other(dest_machine, job.id):
            return None
        eps = 1e-9
        clean_actions = clean_actions or []
        clean_total = sum(duration for _, duration in clean_actions)
        pre_total = clean_total + pre_duration
        dest_total = pre_total + put_duration + post_duration
        start_from = max(self.t, source_ready)
        get_start = start_from
        for _ in range(40):
            earliest_put = get_start + get_duration
            dest_earliest = max(self.t, earliest_put - pre_total)
            dest_start = self.mt.earliest_start(dest_machine, dest_total, dest_earliest)
            put_start = dest_start + pre_total
            put_end = put_start + put_duration
            total_transfer = put_end - get_start
            new_get_start = self.mt.earliest_start(transfer_machine, total_transfer, start_from)
            if abs(new_get_start - get_start) <= eps and get_start + get_duration <= put_start + eps:
                break
            get_start = new_get_start
        else:
            return None
        earliest_put = get_start + get_duration
        dest_earliest = max(self.t, earliest_put - pre_total)
        dest_start = self.mt.earliest_start(dest_machine, dest_total, dest_earliest)
        put_start = dest_start + pre_total
        put_end = put_start + put_duration
        dest_end = put_end + post_duration
        total_transfer = put_end - get_start
        final_get_start = self.mt.earliest_start(transfer_machine, total_transfer, start_from)
        if abs(final_get_start - get_start) > eps:
            return None
        if get_start + get_duration > put_start + eps:
            return None
        if next_hold_step is not None:
            if self._has_future_booking(dest_machine, dest_end):
                return None
            if self._has_future_hold_event(dest_machine, self.t, job.id):
                return None
        log_entries = []
        step_records = {}
        bookings = []
        if source_ready < get_start - eps:
            log_entries.append(
                self._make_log_entry(
                    job.id,
                    get_step,
                    0,
                    source_machine,
                    source_ready,
                    get_start,
                    f"source_block_s{next_hold_step}_to_s{get_step}",
                )
            )
            bookings.append((source_machine, source_ready, get_start))
        get_end = get_start + get_duration
        if get_end < put_start - eps:
            log_entries.append(
                self._make_log_entry(
                    job.id,
                    put_step,
                    0,
                    transfer_machine,
                    get_end,
                    put_start,
                    f"transfer_hold_s{get_step}_to_s{put_step}",
                )
            )
        clean_cursor = dest_start
        for name, duration in clean_actions:
            clean_end = clean_cursor + duration
            log_entries.append(
                self._make_log_entry(name, 0, 0, dest_machine, clean_cursor, clean_end, "cleaning")
            )
            clean_cursor = clean_end
        if pre_step is not None and pre_op is not None and pre_duration > 0:
            pre_end = clean_cursor + pre_duration
            step_records[pre_step] = self._make_step_record(
                job.type, pre_step, pre_op, dest_machine, clean_cursor, pre_end
            )
            log_entries.append(
                self._make_log_entry(
                    job.id,
                    pre_step,
                    pre_op,
                    dest_machine,
                    clean_cursor,
                    pre_end,
                    SPEC[job.type]["ops"][pre_op]["desc"],
                )
            )
            clean_cursor = pre_end
        if abs(clean_cursor - put_start) > 1e-6:
            return None
        step_records[get_step] = self._make_step_record(
            job.type, get_step, get_op, transfer_machine, get_start, get_end
        )
        log_entries.append(
            self._make_log_entry(
                job.id,
                get_step,
                get_op,
                transfer_machine,
                get_start,
                get_end,
                SPEC[job.type]["ops"][get_op]["desc"],
            )
        )
        log_entries.append(
            self._make_log_entry(
                job.id,
                put_step,
                0,
                dest_machine,
                put_start,
                put_end,
                f"dest_load_s{put_step}",
            )
        )
        step_records[put_step] = self._make_step_record(
            job.type, put_step, put_op, transfer_machine, put_start, put_end
        )
        log_entries.append(
            self._make_log_entry(
                job.id,
                put_step,
                put_op,
                transfer_machine,
                put_start,
                put_end,
                SPEC[job.type]["ops"][put_op]["desc"],
            )
        )
        if post_step is not None and post_op is not None and post_duration > 0:
            step_records[post_step] = self._make_step_record(
                job.type, post_step, post_op, dest_machine, put_end, dest_end
            )
            log_entries.append(
                self._make_log_entry(
                    job.id,
                    post_step,
                    post_op,
                    dest_machine,
                    put_end,
                    dest_end,
                    SPEC[job.type]["ops"][post_op]["desc"],
                )
            )
        bookings.append((transfer_machine, get_start, put_end))
        bookings.append((dest_machine, dest_start, dest_end))
        return {
            "job": job,
            "phase": job.phase,
            "urgent": True,
            "source_ready": source_ready,
            "pickup_start": get_start,
            "start": min(get_start, dest_start),
            "end": dest_end,
            "duration": dest_end - min(get_start, dest_start),
            "remaining": self._remaining_work(job),
            "source_release": {
                "machine": source_machine,
                "start": source_ready,
                "end": get_start,
            },
            "bookings": bookings,
            "log_entries": sorted(log_entries, key=lambda item: (item["start"], item["end"], item["machine"])),
            "step_records": step_records,
            "next_hold": {
                "machine": dest_machine,
                "ready_time": dest_end,
                "step": next_hold_step,
            },
        }

    def _plan_transfer_simple(
        self,
        job,
        source_machine,
        source_ready,
        transfer_machine,
        get_step,
        get_op,
        get_duration,
        put_step,
        put_op,
        put_duration,
    ):
        """Plan a simple get/put transfer with no destination booking."""
        eps = 1e-9
        total_transfer = get_duration + put_duration
        get_start = self.mt.earliest_start(transfer_machine, total_transfer, max(self.t, source_ready))
        get_end = get_start + get_duration
        put_end = get_end + put_duration
        log_entries = []
        bookings = [(transfer_machine, get_start, put_end)]
        step_records = {
            get_step: self._make_step_record(job.type, get_step, get_op, transfer_machine, get_start, get_end),
            put_step: self._make_step_record(job.type, put_step, put_op, transfer_machine, get_end, put_end),
        }
        if source_ready < get_start - eps:
            log_entries.append(
                self._make_log_entry(
                    job.id,
                    get_step,
                    0,
                    source_machine,
                    source_ready,
                    get_start,
                    f"source_block_to_s{get_step}",
                )
            )
            bookings.append((source_machine, source_ready, get_start))
        log_entries.append(
            self._make_log_entry(
                job.id,
                get_step,
                get_op,
                transfer_machine,
                get_start,
                get_end,
                SPEC[job.type]["ops"][get_op]["desc"],
            )
        )
        log_entries.append(
            self._make_log_entry(
                job.id,
                put_step,
                put_op,
                transfer_machine,
                get_end,
                put_end,
                SPEC[job.type]["ops"][put_op]["desc"],
            )
        )
        return {
            "job": job,
            "phase": job.phase,
            "urgent": True,
            "source_ready": source_ready,
            "pickup_start": get_start,
            "start": get_start,
            "end": put_end,
            "duration": put_end - get_start,
            "remaining": self._remaining_work(job),
            "source_release": {
                "machine": source_machine,
                "start": source_ready,
                "end": get_start,
            },
            "bookings": bookings,
            "log_entries": log_entries,
            "step_records": step_records,
            "next_hold": None,
        }

    def _plan_source_prep_and_unload(
        self,
        job,
        source_machine,
        source_ready,
        pre_step,
        pre_op,
        pre_duration,
        transfer_machine,
        get_step,
        get_op,
        get_duration,
        put_step,
        put_op,
        put_duration,
    ):
        """Plan a source-side prep op (e.g. LL pump) followed by a get/put unload."""
        eps = 1e-9
        total_transfer = get_duration + put_duration
        start_from = max(self.t, source_ready)
        pre_start = start_from
        for _ in range(30):
            pre_end = pre_start + pre_duration
            get_start = self.mt.earliest_start(transfer_machine, total_transfer, pre_end)
            target_pre_start = max(start_from, get_start - pre_duration)
            new_pre_start = self.mt.earliest_start(source_machine, pre_duration, target_pre_start)
            if abs(new_pre_start - pre_start) <= eps and new_pre_start + pre_duration <= get_start + eps:
                break
            pre_start = new_pre_start
        else:
            return None
        pre_end = pre_start + pre_duration
        get_start = self.mt.earliest_start(transfer_machine, total_transfer, pre_end)
        put_start = get_start + get_duration
        put_end = put_start + put_duration
        log_entries = []
        step_records = {}
        bookings = [(source_machine, source_ready, get_start), (transfer_machine, get_start, put_end)]
        if source_ready < pre_start - eps:
            log_entries.append(
                self._make_log_entry(
                    job.id,
                    pre_step,
                    0,
                    source_machine,
                    source_ready,
                    pre_start,
                    f"source_block_to_s{pre_step}",
                )
            )
        step_records[pre_step] = self._make_step_record(job.type, pre_step, pre_op, source_machine, pre_start, pre_end)
        log_entries.append(
            self._make_log_entry(
                job.id,
                pre_step,
                pre_op,
                source_machine,
                pre_start,
                pre_end,
                SPEC[job.type]["ops"][pre_op]["desc"],
            )
        )
        if pre_end < get_start - eps:
            log_entries.append(
                self._make_log_entry(
                    job.id,
                    get_step,
                    0,
                    source_machine,
                    pre_end,
                    get_start,
                    f"source_hold_s{pre_step}_to_s{get_step}",
                )
            )
        get_end = get_start + get_duration
        step_records[get_step] = self._make_step_record(job.type, get_step, get_op, transfer_machine, get_start, get_end)
        step_records[put_step] = self._make_step_record(job.type, put_step, put_op, transfer_machine, get_end, put_end)
        log_entries.append(
            self._make_log_entry(
                job.id,
                get_step,
                get_op,
                transfer_machine,
                get_start,
                get_end,
                SPEC[job.type]["ops"][get_op]["desc"],
            )
        )
        log_entries.append(
            self._make_log_entry(
                job.id,
                put_step,
                put_op,
                transfer_machine,
                get_end,
                put_end,
                SPEC[job.type]["ops"][put_op]["desc"],
            )
        )
        return {
            "job": job,
            "phase": job.phase,
            "source_ready": source_ready,
            "pickup_start": get_start,
            "start": pre_start,
            "end": put_end,
            "duration": put_end - pre_start,
            "remaining": self._remaining_work(job),
            "source_release": {"machine": source_machine, "start": source_ready, "end": get_start},
            "bookings": bookings,
            "log_entries": sorted(log_entries, key=lambda item: (item["start"], item["end"], item["machine"])),
            "step_records": step_records,
            "next_hold": None,
        }

    # ---- per-phase candidate builders ------------------------------------- #
    def _build_frontend_candidates(self, job):
        """Phase 0: release a new wafer (cassette -> WPU -> aligner)."""
        if not self._can_release_new_job():
            return []
        if self._machine_blocked_by_other(1, job.id):
            return []
        ops = SPEC[job.type]["ops"]
        choices = job.choices()
        step1 = get_step_options(job.type, 1, choices, ops)[0]
        step2 = get_step_options(job.type, 2, choices, ops)[0]
        step3 = get_step_options(job.type, 3, choices, ops)[0]
        get_op, m0, d1 = step1
        put_op, _, d2 = step2
        proc_op, m1, d3 = step3
        start = self.t
        eps = 1e-9
        for _ in range(30):
            m0_start = self.mt.earliest_start(m0, d1 + d2, start)
            m1_start = self.mt.earliest_start(m1, d3, m0_start + d1 + d2)
            target = m1_start - (d1 + d2)
            if abs(target - m0_start) <= eps:
                break
            start = target
        else:
            return []
        start1 = m0_start
        end1 = start1 + d1
        start2 = end1
        end2 = start2 + d2
        start3 = end2
        end3 = start3 + d3
        if self._has_future_booking(m1, end3):
            return []
        if self._has_future_hold_event(m1, self.t, job.id):
            return []
        step_records = {
            1: self._make_step_record(job.type, 1, get_op, m0, start1, end1),
            2: self._make_step_record(job.type, 2, put_op, m0, start2, end2),
            3: self._make_step_record(job.type, 3, proc_op, m1, start3, end3),
        }
        log_entries = [
            self._make_log_entry(job.id, 1, get_op, m0, start1, end1, ops[get_op]["desc"]),
            self._make_log_entry(job.id, 2, put_op, m0, start2, end2, ops[put_op]["desc"]),
            self._make_log_entry(job.id, 3, proc_op, m1, start3, end3, ops[proc_op]["desc"]),
        ]
        return [
            {
                "job": job,
                "phase": job.phase,
                "urgent": False,
                "source_ready": float("inf"),
                "pickup_start": start1,
                "start": start1,
                "end": end3,
                "duration": end3 - start1,
                "remaining": self._remaining_work(job),
                "source_release": None,
                "bookings": [(m0, start1, end2), (m1, start3, end3)],
                "log_entries": log_entries,
                "step_records": step_records,
                "next_hold": {"machine": 1, "ready_time": end3, "step": 3},
            }
        ]

    def _build_aligner_to_ll_candidates(self, job):
        """Phase 1: aligner -> load-lock (LL vent / put / pump)."""
        hold_machine, hold = self._hold_for_job(job)
        if hold_machine != 1 or hold is None:
            return []
        ops = SPEC[job.type]["ops"]
        base_choices = job.choices()
        get_op, transfer_machine, get_duration = get_step_options(job.type, 4, base_choices, ops)[0]
        prep_options = get_step_options(job.type, 5, base_choices, ops)
        candidates = []
        for prep_op, ll_machine, prep_duration in prep_options:
            choices = dict(base_choices)
            choices[5] = (prep_op, ll_machine)
            put_op, _, put_duration = get_step_options(job.type, 6, choices, ops)[0]
            post_op, _, post_duration = get_step_options(job.type, 7, choices, ops)[0]
            candidate = self._plan_transfer_to_destination(
                job=job,
                source_machine=hold_machine,
                source_ready=hold["ready_time"],
                transfer_machine=transfer_machine,
                get_step=4,
                get_op=get_op,
                get_duration=get_duration,
                put_step=6,
                put_op=put_op,
                put_duration=put_duration,
                dest_machine=ll_machine,
                pre_step=5,
                pre_op=prep_op,
                pre_duration=prep_duration,
                post_step=7,
                post_op=post_op,
                post_duration=post_duration,
                next_hold_step=7,
            )
            if candidate is not None:
                candidates.append(candidate)
        return candidates

    def _build_ll_to_pm_candidates(self, job, get_step, put_step, proc_step):
        """Load-lock -> process module (with any required PM cleaning)."""
        hold_machine, hold = self._hold_for_job(job)
        if hold is None or hold_machine not in {2, 3, 6, 7, 8, 9}:
            return []
        ops = SPEC[job.type]["ops"]
        base_choices = job.choices()
        candidates = []
        get_options = get_step_options(job.type, get_step, base_choices, ops)
        for get_op, transfer_machine, get_duration in get_options:
            choices_get = dict(base_choices)
            choices_get[get_step] = (get_op, transfer_machine)
            put_options = get_step_options(job.type, put_step, choices_get, ops)
            for put_op, _, put_duration in put_options:
                choices_put = dict(choices_get)
                choices_put[put_step] = (put_op, transfer_machine)
                proc_options = get_step_options(job.type, proc_step, choices_put, ops)
                if len(proc_options) != 1:
                    continue
                proc_op, pm_machine, proc_duration = proc_options[0]
                clean_actions = self._cleaning_actions(job.type, pm_machine, hold["ready_time"] + get_duration)
                candidate = self._plan_transfer_to_destination(
                    job=job,
                    source_machine=hold_machine,
                    source_ready=hold["ready_time"],
                    transfer_machine=transfer_machine,
                    get_step=get_step,
                    get_op=get_op,
                    get_duration=get_duration,
                    put_step=put_step,
                    put_op=put_op,
                    put_duration=put_duration,
                    dest_machine=pm_machine,
                    post_step=proc_step,
                    post_op=proc_op,
                    post_duration=proc_duration,
                    clean_actions=clean_actions,
                    next_hold_step=proc_step,
                )
                if candidate is not None:
                    candidates.append(candidate)
        return candidates

    def _build_pm_to_ll_candidates(self, job, get_step, prep_step, put_step, post_step=None):
        """Process module -> load-lock (reverse transfer, optional post op)."""
        hold_machine, hold = self._hold_for_job(job)
        if hold is None or hold_machine not in {6, 7, 8, 9}:
            return []
        ops = SPEC[job.type]["ops"]
        base_choices = job.choices()
        candidates = []
        get_options = get_step_options(job.type, get_step, base_choices, ops)
        prep_options = get_step_options(job.type, prep_step, base_choices, ops)
        for get_op, transfer_machine, get_duration in get_options:
            for prep_op, ll_machine, prep_duration in prep_options:
                choices = dict(base_choices)
                choices[get_step] = (get_op, transfer_machine)
                choices[prep_step] = (prep_op, ll_machine)
                put_options = get_step_options(job.type, put_step, choices, ops)
                if post_step is None:
                    post_options = [(None, None, 0.0)]
                else:
                    post_options = get_step_options(job.type, post_step, choices, ops)
                if len(put_options) != 1 or len(post_options) != 1:
                    continue
                put_op, _, put_duration = put_options[0]
                post_op, _, post_duration = post_options[0]
                next_hold_step = put_step if post_step is None else post_step
                candidate = self._plan_transfer_to_destination(
                    job=job,
                    source_machine=hold_machine,
                    source_ready=hold["ready_time"],
                    transfer_machine=transfer_machine,
                    get_step=get_step,
                    get_op=get_op,
                    get_duration=get_duration,
                    put_step=put_step,
                    put_op=put_op,
                    put_duration=put_duration,
                    dest_machine=ll_machine,
                    pre_step=prep_step,
                    pre_op=prep_op,
                    pre_duration=prep_duration,
                    post_step=post_step,
                    post_op=post_op,
                    post_duration=post_duration,
                    next_hold_step=next_hold_step,
                )
                if candidate is not None:
                    candidates.append(candidate)
        return candidates

    def _build_final_unload_candidates(self, job, pre_step, get_step, put_step, expected_hold_step):
        """Final phase: LL pump/vent then unload to cassette B."""
        hold_machine, hold = self._hold_for_job(job)
        if hold is None or hold["step"] != expected_hold_step or hold_machine not in {2, 3}:
            return []
        ops = SPEC[job.type]["ops"]
        base_choices = job.choices()
        pre_options = get_step_options(job.type, pre_step, base_choices, ops)
        get_options = get_step_options(job.type, get_step, base_choices, ops)
        put_options = get_step_options(job.type, put_step, base_choices, ops)
        if len(pre_options) != 1 or len(get_options) != 1 or len(put_options) != 1:
            return []
        pre_op, _, pre_duration = pre_options[0]
        get_op, transfer_machine, get_duration = get_options[0]
        put_op, _, put_duration = put_options[0]
        candidate = self._plan_source_prep_and_unload(
            job=job,
            source_machine=hold_machine,
            source_ready=hold["ready_time"],
            pre_step=pre_step,
            pre_op=pre_op,
            pre_duration=pre_duration,
            transfer_machine=transfer_machine,
            get_step=get_step,
            get_op=get_op,
            get_duration=get_duration,
            put_step=put_step,
            put_op=put_op,
            put_duration=put_duration,
        )
        return [candidate] if candidate is not None else []

    def _build_candidates_for_job(self, job):
        """Dispatch to the right per-phase builder for a job's current phase."""
        if job.status == "IN_PROGRESS" or job.is_completed():
            return []
        if job.type == "A":
            if job.phase == 0:
                return self._build_frontend_candidates(job)
            if job.phase == 1:
                return self._build_aligner_to_ll_candidates(job)
            if job.phase == 2:
                return self._build_ll_to_pm_candidates(job, 8, 9, 10)
            if job.phase == 3:
                return self._build_ll_to_pm_candidates(job, 11, 12, 13)
            if job.phase == 4:
                return self._build_pm_to_ll_candidates(job, 14, 15, 16, None)
            if job.phase == 5:
                return self._build_final_unload_candidates(job, 17, 18, 19, 16)
        if job.type == "B":
            if job.phase == 0:
                return self._build_frontend_candidates(job)
            if job.phase == 1:
                return self._build_aligner_to_ll_candidates(job)
            if job.phase == 2:
                return self._build_ll_to_pm_candidates(job, 8, 9, 10)
            if job.phase == 3:
                return self._build_pm_to_ll_candidates(job, 11, 12, 13, None)
            if job.phase == 4:
                return self._build_final_unload_candidates(job, 14, 15, 16, 13)
        return []

    def _enumerate_candidates(self):
        """All dispatchable candidates across all jobs in the current state."""
        candidates = []
        for job in self.jobs:
            candidates.extend(self._build_candidates_for_job(job))
        return candidates

    def _pick_candidate(self, candidates):
        """Select one candidate according to the active strategy."""
        if not candidates:
            return None
        if self.strategy == "random":
            return self._pick_candidate_random(candidates)
        if self.strategy == "adrs":
            return self._pick_candidate_adrs(candidates)
        return min(candidates, key=lambda candidate: self._strategy_key(candidate, self.strategy))

    def _apply_candidate(self, candidate):
        """Commit a candidate: book machines, log, update job state, queue completion."""
        job = candidate["job"]
        release = candidate["source_release"]
        if release is not None:
            self._release_source_hold(release["machine"], job.id)
        for machine_id, start, end in candidate["bookings"]:
            self.mt.book(machine_id, start, end)
        for entry in candidate["log_entries"]:
            self.log.append(entry)
        for step_num, info in candidate["step_records"].items():
            job.step_info[step_num] = info
        job.status = "IN_PROGRESS"
        job.wait_since = None
        self.focus_job_id = job.id
        heapq.heappush(
            self.eq,
            Event(
                candidate["end"],
                "COMPLETE",
                {
                    "job_id": job.id,
                    "phase": job.phase,
                    "next_hold": candidate["next_hold"],
                },
            ),
        )
        if self.verbose:
            print(
                f"[SCHED] t={self.t:.1f}: {job.id} phase{job.phase} "
                f"start={candidate['start']:.1f} end={candidate['end']:.1f}"
            )

    def _process_completion(self, data):
        """Handle a COMPLETE event: advance the job's phase and register its hold."""
        job = self._job_by_id(data["job_id"])
        if job is None:
            return
        next_hold = data["next_hold"]
        if next_hold is not None:
            self.source_holds[next_hold["machine"]] = {
                "job_id": job.id,
                "step": next_hold["step"],
                "ready_time": next_hold["ready_time"],
            }
        job.phase += 1
        job.status = "COMPLETED" if job.is_completed() else "WAITING"
        job.wait_since = None if job.is_completed() else self.t
        if job.is_completed() and self.focus_job_id == job.id:
            self.focus_job_id = None
        if self.verbose and job.is_completed():
            print(f"  [{job.id}] COMPLETED at t={self.t:.1f}")

    def _advance_time(self):
        """Jump the clock to the next event or earliest candidate start."""
        candidates = self._enumerate_candidates()
        next_event = self.eq[0].time if self.eq else float("inf")
        next_start = min((candidate["start"] for candidate in candidates), default=float("inf"))
        next_time = min(next_event, next_start)
        if next_time == float("inf"):
            return False
        self.t = next_time
        return True

    def run(self):
        """Run the scheduler to completion. Returns ``(log, jobs)``."""
        while True:
            self._settle_events()
            eps = 1e-9
            candidates = self._enumerate_candidates()
            ready = [candidate for candidate in candidates if candidate["start"] <= self.t + eps]
            chosen = self._pick_candidate(ready)
            if chosen is not None:
                self._apply_candidate(chosen)
                continue
            if not self._advance_time():
                break
        return self.log, self.jobs


# =========================================================================== #
# Validator                                                                   #
# =========================================================================== #
class Validator:
    """Checks a produced schedule against all feasibility constraints.

    After ``run_all`` the ``errors`` list holds one message per violation;
    an empty list means the schedule is feasible. Checks cover completion,
    machine conflicts, step precedence, and the three PM cleaning rules.
    """

    def __init__(self, log, jobs):
        self.log = log
        self.jobs = {job.id: job for job in jobs}
        self.errors = []

    def run_all(self, quiet=False):
        self.errors = []
        self._check_completion()
        self._check_machine_conflicts()
        self._check_precedence()
        self._check_periodic_cleaning()
        self._check_process_dep_cleaning()
        self._check_idle_cleaning()
        if not quiet:
            if self.errors:
                print(f"FAIL ({len(self.errors)} errors):")
                for error in self.errors:
                    print(f"  {error}")
            else:
                print("Validation OK.")
        return len(self.errors) == 0

    def _check_completion(self):
        for job_id, job in self.jobs.items():
            if not job.is_completed():
                self.errors.append(f"Job {job_id} not completed.")
                continue
            for step_num in range(1, SPEC[job.type]["num_steps"] + 1):
                if step_num not in job.step_info:
                    self.errors.append(f"Job {job_id} missing step {step_num}.")

    def _check_machine_conflicts(self):
        machine_usage = defaultdict(list)
        for entry in self.log:
            machine_usage[entry["machine"]].append(entry)
        eps = 1e-6
        for machine_id, entries in sorted(machine_usage.items()):
            entries.sort(key=lambda item: item["start"])
            for idx in range(1, len(entries)):
                prev_entry = entries[idx - 1]
                curr_entry = entries[idx]
                if curr_entry["start"] < prev_entry["end"] - eps:
                    self.errors.append(
                        f"Machine M{machine_id}: '{curr_entry['job']}' ({curr_entry['start']:.2f}) "
                        f"overlaps '{prev_entry['job']}' (end {prev_entry['end']:.2f})"
                    )

    def _check_precedence(self):
        eps = 1e-9
        for job_id, job in self.jobs.items():
            for prev_step, next_step in PRECEDENCE[job.type]:
                prev_info = job.step_info.get(prev_step)
                next_info = job.step_info.get(next_step)
                if prev_info and next_info and next_info["start"] < prev_info["end"] - eps:
                    self.errors.append(
                        f"Precedence {job_id}: step{next_step} start {next_info['start']:.2f} "
                        f"< step{prev_step} end {prev_info['end']:.2f}"
                    )

    def _pm_timeline(self, pm):
        timeline = []
        for entry in self.log:
            if entry["machine"] != pm:
                continue
            is_clean = "clean" in entry.get("job", "").lower()
            if entry["op"] == 0 and not is_clean:
                continue
            job_type = entry["job"].split("-")[0] if "-" in entry.get("job", "") and not is_clean else None
            timeline.append({**entry, "is_clean": is_clean, "job_type": job_type})
        timeline.sort(key=lambda item: item["start"])
        return timeline

    def _check_periodic_cleaning(self):
        for pm in PM_MACHINES:
            limit = PM_CLEAN_LIMITS[pm]
            count = 0
            for entry in self._pm_timeline(pm):
                if entry["is_clean"]:
                    count = 0
                else:
                    count += 1
                    if count > limit:
                        self.errors.append(
                            f"Periodic M{pm}: {count} wafers (limit={limit}) at '{entry['job']}' "
                            f"t={entry['start']:.1f}"
                        )

    def _check_process_dep_cleaning(self):
        for pm in PMCD_MACHINES:
            last = None
            for entry in self._pm_timeline(pm):
                if entry["is_clean"] and entry["duration"] >= FULL_CLEAN_MIN_SECONDS:
                    last = None
                elif not entry["is_clean"]:
                    if entry["job_type"] == "A" and last == "B":
                        self.errors.append(
                            f"ProcessDep M{pm}: A '{entry['job']}' (t={entry['start']:.1f}) after B"
                        )
                    last = entry["job_type"]

    def _check_idle_cleaning(self):
        for pm in PM_MACHINES:
            timeline = self._pm_timeline(pm)
            for idx in range(1, len(timeline)):
                prev_entry = timeline[idx - 1]
                curr_entry = timeline[idx]
                if not curr_entry["is_clean"] and curr_entry.get("job_type") == "A":
                    gap = curr_entry["start"] - prev_entry["end"]
                    if gap > PM_IDLE_GAP_THRESHOLD_SECONDS:
                        cleaned = any(
                            timeline[k]["is_clean"] and timeline[k]["duration"] >= FULL_CLEAN_MIN_SECONDS
                            for k in range(max(0, idx - 3), idx)
                        )
                        if not cleaned:
                            self.errors.append(
                                f"IdleTime M{pm}: {gap:.0f}s before A '{curr_entry['job']}' "
                                f"t={curr_entry['start']:.1f}"
                            )
