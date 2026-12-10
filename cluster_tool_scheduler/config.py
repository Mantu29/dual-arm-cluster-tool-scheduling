"""
Problem configuration for the dual-arm single cluster tool (SCT) scheduler.

All machine identifiers, cleaning parameters, phase definitions and step
precedence relations for the two wafer types (A and B) live here so that the
problem definition is kept separate from the scheduling logic.

Machine identifiers (as used in the instance spreadsheet and throughout the
code) map to the physical stations of the cluster tool described in the paper:

    id  name      station
    --  --------  ---------------------------------------------
    0   F1        single-arm robot R1 (cassette / WPU / load-lock moves)
    1   Aligner   wafer positioning unit (WPU)
    2   LLA       load-lock 1 (LL1)
    3   LLB       load-lock 2 (LL2)
    4   Blade1    dual-arm robot R2, blade 1 (R2-B1)
    5   Blade2    dual-arm robot R2, blade 2 (R2-B2)
    6   CHA       process module A (PMA)
    7   CHB       process module B (PMB)
    8   CHC       process module C (PMC)
    9   CHD       process module D (PMD)
"""

# --------------------------------------------------------------------------- #
# Machines                                                                     #
# --------------------------------------------------------------------------- #
MACHINE_NAMES = {
    0: "F1",
    1: "Aligner",
    2: "LLA",
    3: "LLB",
    4: "Blade1",
    5: "Blade2",
    6: "CHA",
    7: "CHB",
    8: "CHC",
    9: "CHD",
}

# Process modules (PMs) subject to cleaning constraints.
PM_MACHINES = {6, 7, 8, 9}        # PMA, PMB, PMC, PMD
PMCD_MACHINES = {8, 9}            # PMC, PMD only (process-dependent cleaning)

# --------------------------------------------------------------------------- #
# Cleaning parameters                                                          #
# --------------------------------------------------------------------------- #
# Periodic cleaning: a PM must be cleaned after processing this many wafers.
#
# NOTE ON CONFIGURATION ("newCH" vs. paper values)
# ------------------------------------------------
# The values below reproduce the "newCH" configuration (the data file shipped
# in data/data_newCH_Process.xlsx). The manuscript (Section 2, PM cleaning
# constraints) instead states PMC/PMD are cleaned every 3 wafers with a
# 30-second periodic clean. To reproduce the manuscript configuration, set:
#     PM_CLEAN_LIMITS = {6: 15, 7: 15, 8: 3, 9: 3}
#     PM_PERIODIC_CLEAN_SECONDS = 30
PM_CLEAN_LIMITS = {6: 15, 7: 15, 8: 4, 9: 4}

# Duration (seconds) of each type of cleaning action.
PM_PERIODIC_CLEAN_SECONDS = 200   # periodic clean after PM_CLEAN_LIMITS wafers
PM_PROCESS_CLEAN_SECONDS = 300    # process-dependent clean (type-A after type-B on PMC/PMD)
PM_IDLE_CLEAN_SECONDS = 300       # idle-time clean before a type-A wafer

# A PM idle for longer than this (seconds) requires an idle clean before the
# next type-A wafer may be processed.
PM_IDLE_GAP_THRESHOLD_SECONDS = 300

# Minimum duration (seconds) for a cleaning action to count as a "full" clean
# that resets the process-dependent / idle-time cleaning requirements. Periodic
# cleans shorter than this do NOT reset those requirements.
FULL_CLEAN_MIN_SECONDS = 299.9

# --------------------------------------------------------------------------- #
# Heuristics                                                                   #
# --------------------------------------------------------------------------- #
SUPPORTED_STRATEGIES = {"random", "spt", "lpt", "ema", "fopnr", "adrs"}

# --------------------------------------------------------------------------- #
# Phase model                                                                  #
# --------------------------------------------------------------------------- #
# The recipe of each wafer type is grouped into "phases"; each phase is one
# blocking transfer/processing bundle dispatched as a unit by the scheduler.
PHASE_COUNT = {"A": 6, "B": 5}

# Rough remaining-work estimate (seconds) per phase, used for tie-breaking and
# the adaptive rollout (ADRS) state score. Index = phase number.
ROUGH_PHASE_WORK = {
    "A": [0.4, 49.4, 133.0, 86.0, 60.3, 2.5],
    "B": [0.4, 49.4, 36.0, 60.3, 2.5],
}

# --------------------------------------------------------------------------- #
# Step precedence (step -> step) for each wafer type                           #
# --------------------------------------------------------------------------- #
# Used by the validator to confirm no successor step starts before its
# predecessor finishes.
PRECEDENCE = {
    "A": [
        (1, 2), (2, 3), (3, 4), (4, 6), (5, 6), (6, 7), (7, 8), (8, 9),
        (9, 10), (10, 11), (11, 12), (12, 13), (13, 14), (14, 16), (15, 16),
        (16, 17), (17, 18), (18, 19),
    ],
    "B": [
        (1, 2), (2, 3), (3, 4), (4, 6), (5, 6), (6, 7), (7, 8), (8, 9),
        (9, 10), (10, 11), (11, 13), (12, 13), (13, 14), (14, 15), (15, 16),
    ],
}
