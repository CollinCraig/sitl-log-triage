# Injected faults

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
