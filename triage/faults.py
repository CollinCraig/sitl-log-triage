"""Fault catalogue: every injected fault is a set of ArduPilot SITL (SIM_*) parameters.

Parameter names are those of Copter 4.7.2 (libraries/SITL/SITL.cpp, SIM_GPS.cpp,
SITL_Baro.cpp at commit fb773567). The generator sets them over MAVLink at the
onset time and restores the previous values at the end time. See FAULTS.md.

A fault definition is a function (severity, rng) -> (variant, params), where
params maps a SIM_ parameter name to the value it takes during the fault.
"""

# One degree of latitude is about 111 km. SIM_GPS1_GLTCH_X/Y are in degrees.
METRES_PER_DEG = 111_320.0

CLASSES = ("gps_loss", "gps_glitch", "baro", "compass", "vibration", "battery_sag", "rc_loss")
SEVERITIES = (1, 2, 3)


def _gps_loss(severity, rng):
    # Total loss of the only GPS. Severity does not change the parameter; it is carried by the duration.
    return "disable", {"SIM_GPS1_ENABLE": 0}


def _gps_glitch(severity, rng):
    metres = {1: 6.0, 2: 20.0, 3: 60.0}[severity]
    axis = rng.choice(["X", "Y"])
    sign = rng.choice([-1, 1])
    return f"offset_{axis.lower()}", {f"SIM_GPS1_GLTCH_{axis}": round(sign * metres / METRES_PER_DEG, 9)}


def _baro(severity, rng):
    # SITL Copter has two barometers. Both get the fault; with one faulty baro the autopilot just switches.
    if rng.random() < 0.5:
        return "freeze", {"SIM_BARO_FREEZE": 1, "SIM_BAR2_FREEZE": 1}
    rate = {1: 0.3, 2: 0.8, 3: 2.0}[severity] * rng.choice([-1, 1])
    return "drift", {"SIM_BARO_DRIFT": rate, "SIM_BAR2_DRIFT": rate}


def _compass(severity, rng):
    # Offset in milligauss on one horizontal axis of all three simulated compasses.
    milligauss = {1: 80, 2: 200, 3: 450}[severity] * rng.choice([-1, 1])
    axis = rng.choice(["X", "Y"])
    return f"offset_{axis.lower()}", {f"SIM_MAG{i}_OFS_{axis}": milligauss for i in (1, 2, 3)}


def _vibration(severity, rng):
    # SIM_VIB_FREQ_* switches the vibration model on; SIM_ACCn_RND is its amplitude in m/s/s.
    amplitude = {1: 1.5, 2: 4.0, 3: 9.0}[severity]
    freq = rng.choice([90, 150, 220])
    params = {f"SIM_VIB_FREQ_{a}": freq for a in "XYZ"}
    params.update({f"SIM_ACC{i}_RND": amplitude for i in (1, 2, 3)})
    return f"freq_{freq}", params


def _battery_sag(severity, rng):
    # SIM_BATT_VOLTAGE re-initialises the simulated pack voltage (default 12.6 V): a step drop.
    return "step", {"SIM_BATT_VOLTAGE": {1: 11.5, 2: 10.9, 3: 10.2}[severity]}


def _rc_loss(severity, rng):
    # 1 = no RC pulses. Severity is carried by the duration.
    return "no_pulses", {"SIM_RC_FAIL": 1}


FAULTS = {
    "gps_loss": _gps_loss,
    "gps_glitch": _gps_glitch,
    "baro": _baro,
    "compass": _compass,
    "vibration": _vibration,
    "battery_sag": _battery_sag,
    "rc_loss": _rc_loss,
}
assert tuple(FAULTS) == CLASSES
