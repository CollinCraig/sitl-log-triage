"""Fault catalogue of manifest version 3: the harder dataset.

Version 2 faults were sharp steps on quiet signals, on every redundant sensor at once, and the
rule baseline found almost all of them. Version 3 keeps the seven class names (so the prediction
format and both reference tools are unchanged) and adds, inside each class:

  - severities below the baseline's thresholds,
  - gradual faults (a slow GPS drift, a pack that sags as it is drawn down, slow barometer drift),
  - partial faults (one compass of three, one barometer of two, one IMU of two),
  - noise on GPS and battery in every run, clean or not (see NUISANCE in manifest_v3.py).

A fault is a cell (variant, severity). SEVERITY maps each cell to one magnitude. That table is
the only thing that calibration on the version 3 pilot split may change. CALIBRATION_ROUND counts
the changes and FROZEN ends them. The plan of cells for each class (PLAN) and the number of runs
for each class (COUNTS) are fixed at registration.

Parameter names are those of Copter 4.7.2 (libraries/SITL/SITL.cpp, SIM_GPS.cpp, SITL_Baro.cpp,
SIM_Battery.cpp at commit fb773567). See FAULTS.md.
"""
from .faults import CLASSES, METRES_PER_DEG

CALIBRATION_ROUND = 2
FROZEN = True   # frozen after calibration round 2 (pilot baseline macro F1 0.62)

# (class, variant) -> {severity: magnitude}. Units are in the comment of each line.
SEVERITY = {
    ("gps_glitch", "step"): {1: 1.0, 2: 2.5, 3: 6.0},        # m, horizontal jump that stays
    ("gps_glitch", "drift"): {1: 3.0, 2: 6.0, 3: 12.0},      # m, peak of a slow out-and-back drift
    ("gps_glitch", "alt_step"): {1: 1.0, 2: 3.0, 3: 8.0},    # m, jump of the GPS altitude only
    ("gps_loss", "disable"): {1: 0, 2: 0, 3: 0},             # GPS off (same for every severity)
    ("gps_loss", "byteloss"): {1: 0.3, 2: 0.6, 3: 1.5},      # % of GPS serial bytes lost (fixes drop out)
    ("compass", "offset_all"): {1: 25, 2: 45, 3: 80},        # mGauss on one axis of all three compasses
    ("compass", "offset_one"): {1: 60, 2: 120, 3: 250},      # mGauss on one axis of one compass
    ("compass", "motor"): {1: 0.5, 2: 1.0, 3: 2.0},          # mGauss for each amp of battery current
    ("baro", "drift_all"): {1: 0.08, 2: 0.15, 3: 0.30},      # m/s on both barometers
    ("baro", "drift_one"): {1: 0.15, 2: 0.30, 3: 0.60},      # m/s on one barometer
    ("baro", "freeze_all"): {1: 1, 2: 1, 3: 1},              # both barometers repeat their last value
    ("baro", "freeze_one"): {1: 1, 2: 1, 3: 1},              # one barometer repeats its last value
    ("vibration", "all"): {1: 1.2, 2: 2.1, 3: 4.0},          # m/s/s on both IMUs
    ("vibration", "one_imu"): {1: 2.0, 2: 4.0, 3: 8.0},      # m/s/s on one IMU
    ("battery_sag", "step"): {1: 11.6, 2: 11.2, 3: 10.8},    # V, resting pack voltage steps down
    ("battery_sag", "weak_pack"): {1: 0.60, 2: 0.40, 3: 0.25},  # Ah, capacity left: voltage sags as charge is drawn
    ("rc_loss", "no_pulses"): {1: 1, 2: 1, 3: 1},            # receiver gives no pulses
}

# Cells for each class, in the order they are used. A split with n faults of a class takes the
# first n (and starts again from the top if n is larger). The trivially found cells of version 2
# (GPS off, battery step) appear once in the dev split and are not dropped.
PLAN = {
    "gps_glitch": [("step", 2), ("drift", 2), ("alt_step", 2), ("step", 1), ("drift", 1), ("step", 3), ("drift", 3),
                   ("alt_step", 1), ("alt_step", 3), ("drift", 2)],
    "compass": [("offset_all", 2), ("motor", 2), ("offset_one", 2), ("offset_all", 1), ("offset_all", 3),
                ("motor", 1), ("motor", 3), ("offset_one", 1), ("offset_one", 3)],
    "gps_loss": [("byteloss", 2), ("disable", 2), ("byteloss", 1), ("byteloss", 3), ("byteloss", 2)],
    "baro": [("drift_all", 2), ("freeze_one", 2), ("drift_one", 2), ("freeze_all", 2), ("drift_all", 1),
             ("drift_all", 3)],
    "vibration": [("all", 2), ("one_imu", 2), ("all", 1), ("all", 3), ("one_imu", 1)],
    "battery_sag": [("step", 2), ("weak_pack", 2), ("weak_pack", 1), ("weak_pack", 3)],
    "rc_loss": [("no_pulses", 2)],
}
assert set(PLAN) == set(CLASSES)

# Faulted runs for each class in each split. GPS and compass classes get the most runs.
COUNTS = {
    "pilot": {"gps_glitch": 3, "compass": 2, "gps_loss": 1, "baro": 1, "vibration": 1, "battery_sag": 1, "rc_loss": 1},
    "dev": {"gps_glitch": 7, "compass": 6, "gps_loss": 3, "baro": 4, "vibration": 3, "battery_sag": 3, "rc_loss": 2},
    "test": {"gps_glitch": 10, "compass": 9, "gps_loss": 5, "baro": 6, "vibration": 5, "battery_sag": 4, "rc_loss": 3},
}
CLEAN = {"pilot": 2, "dev": 8, "test": 12}
# A reserve block of the same size as test, with its own seeds, registered with the frozen manifest so
# that doubling the test split never needs a change to a registered file. It continues the cell order
# where test stops. Whether it is flown is written in EVAL-PLAN.md before any test run.
COUNTS["test_ext"] = dict(COUNTS["test"])
CLEAN["test_ext"] = CLEAN["test"]
CELL_OFFSET = {"test_ext": COUNTS["test"]}

RAMP_PROFILE = "triangle"   # the driver ramps the parameter up to the value and back within the duration
STEP_PROFILE = "step"


def build(fault_class, variant, severity, rng):
    """Return (params, profile, detail). params maps each SIM_ parameter to its value during the fault
    (for a triangle profile: its peak value). detail names the sensor or axis that the seed picked."""
    size = SEVERITY[(fault_class, variant)][severity]
    key = (fault_class, variant)
    if key == ("gps_glitch", "step") or key == ("gps_glitch", "drift"):
        axis, sign = rng.choice(["X", "Y"]), rng.choice([-1, 1])
        profile = STEP_PROFILE if variant == "step" else RAMP_PROFILE
        return {f"SIM_GPS1_GLTCH_{axis}": round(sign * size / METRES_PER_DEG, 9)}, profile, f"axis {axis}"
    if key == ("gps_glitch", "alt_step"):
        return {"SIM_GPS1_GLTCH_Z": float(rng.choice([-1, 1]) * size)}, STEP_PROFILE, "altitude"
    if key == ("gps_loss", "disable"):
        return {"SIM_GPS1_ENABLE": 0}, STEP_PROFILE, "the only GPS"
    if key == ("gps_loss", "byteloss"):
        return {"SIM_GPS1_BYTELOS": float(size)}, STEP_PROFILE, "the only GPS"
    if key == ("compass", "offset_all"):
        axis, sign = rng.choice(["X", "Y"]), rng.choice([-1, 1])
        return {f"SIM_MAG{i}_OFS_{axis}": float(sign * size) for i in (1, 2, 3)}, STEP_PROFILE, f"axis {axis}"
    if key == ("compass", "offset_one"):
        which, axis, sign = rng.choice([1, 2, 3]), rng.choice(["X", "Y"]), rng.choice([-1, 1])
        return {f"SIM_MAG{which}_OFS_{axis}": float(sign * size)}, STEP_PROFILE, f"compass {which} axis {axis}"
    if key == ("compass", "motor"):
        axis, sign = rng.choice(["X", "Y", "Z"]), rng.choice([-1, 1])
        return {f"SIM_MAG_MOT_{axis}": float(sign * size)}, STEP_PROFILE, f"axis {axis}"
    if key == ("baro", "drift_all"):
        rate = float(rng.choice([-1, 1]) * size)
        return {"SIM_BARO_DRIFT": rate, "SIM_BAR2_DRIFT": rate}, STEP_PROFILE, "both barometers"
    if key == ("baro", "drift_one"):
        which, rate = rng.choice(["BARO", "BAR2"]), float(rng.choice([-1, 1]) * size)
        return {f"SIM_{which}_DRIFT": rate}, STEP_PROFILE, "barometer 1" if which == "BARO" else "barometer 2"
    if key == ("baro", "freeze_all"):
        return {"SIM_BARO_FREEZE": 1, "SIM_BAR2_FREEZE": 1}, STEP_PROFILE, "both barometers"
    if key == ("baro", "freeze_one"):
        which = rng.choice(["BARO", "BAR2"])
        return {f"SIM_{which}_FREEZE": 1}, STEP_PROFILE, "barometer 1" if which == "BARO" else "barometer 2"
    if key == ("vibration", "all") or key == ("vibration", "one_imu"):
        freq = rng.choice([90, 150, 220])
        imus = (1, 2) if variant == "all" else (rng.choice([1, 2]),)
        params = {f"SIM_VIB_FREQ_{a}": freq for a in "XYZ"}
        params.update({f"SIM_ACC{i}_RND": float(size) for i in imus})
        return params, STEP_PROFILE, f"{freq} Hz, IMU {' and '.join(str(i) for i in imus)}"
    if key == ("battery_sag", "step"):
        return {"SIM_BATT_VOLTAGE": float(size)}, STEP_PROFILE, "resting voltage"
    if key == ("battery_sag", "weak_pack"):
        return {"SIM_BATT_CAP_AH": float(size)}, STEP_PROFILE, "capacity"
    if key == ("rc_loss", "no_pulses"):
        return {"SIM_RC_FAIL": 1}, STEP_PROFILE, "receiver"
    raise KeyError(key)
