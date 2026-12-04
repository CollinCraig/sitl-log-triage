# Injected faults

## Release 2 (manifest v4)

Twenty-eight flights inject a single fault and twelve fly clean. The generator exercises GPS altitude, barometer 2 (`SIM_BAR2_DRIFT`) and accelerometer 2 (`SIM_ACC2_RND`, logged as IMU 1). The RC switch `SIM_RC_FAIL=2` sets throttle to 950 µs. Four RC flights share this setpoint but differ in timing and flight conditions. The [scorecard](results/v2-scorecard.md) lists all seven magnitude ranges, event durations and sensor coverage.

## Release 1 catalogue

Every fault is a set of ArduPilot SITL parameters (`SIM_*`). The generator sets them over MAVLink at the onset time
and puts the earlier values back at the end time. The parameter names are those of Copter 4.7.2 (source commit
`fb773567`, files `libraries/SITL/SITL.cpp`, `SIM_GPS.cpp`, `SITL_Baro.cpp`). The code is `triage/faults.py`.

Each faulted run has exactly one fault. The fault starts 20 s to 38 s after arming and lasts 8 s to 15 s. Both values
come from the run seed.

| Class | Variant | Parameters during the fault | Severity 1 / 2 / 3 | What the simulator does |
|---|---|---|---|---|
| `gps_loss` | `disable` | `SIM_GPS1_ENABLE=0` | same for all | The only GPS stops sending data. |
| `gps_glitch` | `offset_x`, `offset_y` | `SIM_GPS1_GLTCH_X` or `_Y` (degrees) | 6 m / 20 m / 60 m | The GPS position jumps north-south (X) or east-west (Y) and stays shifted. The sign comes from the seed. |
| `baro` | `drift` | `SIM_BARO_DRIFT`, `SIM_BAR2_DRIFT` (m/s) | 0.3 / 0.8 / 2.0 m/s | Both barometers drift up or down. The drift that built up stays after the fault ends. |
| `baro` | `freeze` | `SIM_BARO_FREEZE=1`, `SIM_BAR2_FREEZE=1` | same for all | Both barometers repeat their last value (stale data). |
| `compass` | `offset_x`, `offset_y` | `SIM_MAG1_OFS_*`, `SIM_MAG2_OFS_*`, `SIM_MAG3_OFS_*` (milligauss) | 80 / 200 / 450 mGauss | All three compasses get a constant offset on one horizontal axis. |
| `vibration` | `freq_90`, `freq_150`, `freq_220` | `SIM_VIB_FREQ_X/Y/Z` (Hz), `SIM_ACC1/2/3_RND` (m/s/s) | 1.5 / 4.0 / 9.0 m/s/s | All three accelerometers get a vibration of that frequency and amplitude while the motors run. |
| `battery_sag` | `step` | `SIM_BATT_VOLTAGE` (V, normally 12.6) | 11.5 / 10.9 / 10.2 V | The pack voltage steps down, then steps back at the end. |
| `rc_loss` | `no_pulses` | `SIM_RC_FAIL=1` | same for all | The RC receiver gives no pulses. |

Notes:

- The fault goes to every redundant sensor (both barometers, all compasses, all accelerometers). With a fault on one
  sensor only, the autopilot switches to a healthy one and the flight shows almost nothing.
- "EKF variance spikes" are not a class of their own. They are a symptom of the GPS, compass and vibration faults.
- The autopilot is free to react. A fault can cause a failsafe (for example RTL after RC loss). The mission script
  does not fight the failsafe. At the planned end of the flight it commands LAND.
- Every run, clean or not, also gets wind from its seed (`SIM_WIND_SPD` 0 to 7 m/s, `SIM_WIND_DIR`, `SIM_WIND_TURB` 0
  to 1.5). So unusual motion alone does not mean a fault.
- Other sensor noise is the SITL default. The default barometer noise is zero (`SIM_BARO_RND 0` in `copter.parm`),
  which makes barometer faults easier to see than on a real vehicle.

## Ground truth

The onset and end times in a label come from the raw log itself: the times of the `PARM` records that the autopilot
writes when a `SIM_*` parameter changes. The generator also records the times it sent the changes and refuses the run
if the two differ by more than 2 s. All times are seconds since autopilot boot (`TimeUS / 1e6`).

## What is removed before a tool sees a log

- Every `PARM` record of a `SIM_*` parameter. These records are the fault injection itself.
- Every record of the simulator-truth types `SIM` and `SIM2` (true position and attitude), with the `FMT` and `FMTU`
  records that declare them. A real vehicle log has no such records.

Every other record is copied byte for byte. The generator refuses a blinded log that still contains the text `SIM_` or
a `SIM*` record type.

# Version 3 faults (the harder dataset)

Manifest version 3 keeps the seven class names. Inside each class it adds weaker, gradual and partial faults. The
code is `triage/faults_v3.py`. A fault is a cell: a variant and a severity from 1 to 3. The table `SEVERITY` in that
file gives the magnitude of each cell. The frozen magnitudes are also written into `manifest/v3.json`.

| Class | Variant | Parameters during the fault | Unit of the magnitude | What the simulator does |
|---|---|---|---|---|
| `gps_glitch` | `step` | `SIM_GPS1_GLTCH_X` or `_Y` | m | The GPS position jumps sideways and stays shifted. |
| `gps_glitch` | `drift` | `SIM_GPS1_GLTCH_X` or `_Y`, ramped | m at the peak | The GPS position drifts away slowly and comes back, in steps of 0.2 s. No sharp edge. |
| `gps_glitch` | `alt_step` | `SIM_GPS1_GLTCH_Z` | m | Only the GPS altitude jumps. The barometers stay right. |
| `gps_loss` | `disable` | `SIM_GPS1_ENABLE=0` | none | The only GPS stops sending data. |
| `gps_loss` | `byteloss` | `SIM_GPS1_BYTELOS` | % of serial bytes | Some GPS messages are damaged, so single fixes or runs of fixes are missing. |
| `compass` | `offset_all` | `SIM_MAG1/2/3_OFS_X` or `_Y` | mGauss | All three compasses get the same offset on one axis. |
| `compass` | `offset_one` | `SIM_MAGn_OFS_X` or `_Y` for one n | mGauss | One compass of three gets an offset. The seed picks which. Compass 1 is the one the autopilot uses. |
| `compass` | `motor` | `SIM_MAG_MOT_X`, `_Y` or `_Z` | mGauss for each amp | Interference from the motor current: the offset follows the battery current. |
| `baro` | `drift_all` | `SIM_BARO_DRIFT`, `SIM_BAR2_DRIFT` | m/s | Both barometers drift. The drift that built up stays after the fault ends. |
| `baro` | `drift_one` | one of the two | m/s | One barometer drifts. Barometer 1 is the one the autopilot uses. |
| `baro` | `freeze_all` | `SIM_BARO_FREEZE=1`, `SIM_BAR2_FREEZE=1` | none | Both barometers repeat their last value. |
| `baro` | `freeze_one` | one of the two | none | One barometer repeats its last value. |
| `vibration` | `all` | `SIM_VIB_FREQ_X/Y/Z`, `SIM_ACC1_RND`, `SIM_ACC2_RND` | m/s/s | Both IMUs get a vibration while the motors run. The `VIBE` record shows about 0.64 of the magnitude. |
| `vibration` | `one_imu` | `SIM_VIB_FREQ_X/Y/Z`, one `SIM_ACCn_RND` | m/s/s | One IMU of two gets the vibration. |
| `battery_sag` | `step` | `SIM_BATT_VOLTAGE` | V | The resting pack voltage steps down, then back up at the end. |
| `battery_sag` | `weak_pack` | `SIM_BATT_CAP_AH` | Ah left | The pack capacity collapses. The voltage then falls as the motors draw charge: a sag under load with no step down. |
| `rc_loss` | `no_pulses` | `SIM_RC_FAIL=1` | none | The RC receiver gives no pulses. |

Nuisance in every version 3 run, clean or not (drawn from the run seed):

- Wind and turbulence, and barometer noise 0.2 m, as in version 2.
- GPS: a slow altitude error of 0 m to 0.6 m (`SIM_GPS1_NOISE`), 9 to 14 satellites (`SIM_GPS1_NUMSATS`), a reported
  accuracy of 0.3 m to 0.8 m (`SIM_GPS1_ACC`), and 0 % to 0.06 % lost serial bytes (`SIM_GPS1_BYTELOS`), which drops
  a single fix now and then.
- Battery: a finite pack of 3.0 Ah to 6.0 Ah (`SIM_BATT_CAP_AH`). With the simulator default of 0 the voltage is a
  constant 12.6 V. With a capacity the voltage falls slowly through the flight and moves with the motor current.
- This simulator has no parameter for horizontal GPS position noise. The GPS position itself stays noise-free.

Simulator behaviour to know:

- `weak_pack`: when `SIM_BATT_CAP_AH` changes, the simulator sets the pack to full charge. So the voltage steps **up**
  by about 0.1 V to 0.2 V at the onset, then sags, then steps up again at the end. A real weak pack has no such
  steps up.
- `byteloss`: 0.2 % and more before take-off blocks arming ("GPS 1: not healthy"). 1.5 % in flight gave gaps of up
  to 4 s and an EKF failsafe landing in the mechanism probe.
- The simulator logs two IMUs, two barometers and three compasses. In a healthy run the redundant sensors do not
  all log the same values. On the 12 clean test flights the audit found magnetometer X equal on every sample pair,
  but barometer altitude and IMU acceleration X differed on nearly every pair. A nonzero difference is normal for
  those channels. The healthy differences are small and regular, so a change in them can still make a partial
  fault stand out. (Corrected after review. This note first said that the redundant sensors log the same values.)

Ground truth times in version 3 are the first `PARM` record after arming that moves a fault parameter away from its
earlier value, and the last one that moves it back (`dflog.change_times`). For a step fault this is the same rule as
before. For the `drift` ramp the onset is the first small step and the end is the return to zero.

Each version 3 run flies inside a private network namespace (`scripts/netns-run.sh`): the simulator and the driver
see only their own loopback interface.
