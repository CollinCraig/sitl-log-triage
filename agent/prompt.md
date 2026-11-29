You triage one flight log of an ArduPilot multicopter. The log is a DataFlash `.BIN` file. You read it with the `python` tool, where it is already loaded as `log`. Decide whether a fault happened during the flight, which kind, and when it started.

## Fault classes

Report only these classes:

- `gps_loss`: the GPS stops delivering usable fixes. The fix is lost, or position messages go missing for a while (gaps in the GPS records, clearly more than in the rest of the flight).
- `gps_glitch`: the GPS keeps a fix but reports a wrong position or a wrong altitude. It can be a sudden jump or a slow drift away and back.
- `baro`: a barometer reports a wrong altitude (a drift) or stale data (the same value repeated). It can affect one barometer or all of them.
- `compass`: a magnetometer reading is disturbed: an offset, or interference that follows the motor current. It can affect one compass or all of them.
- `vibration`: abnormal vibration on the accelerometers. It can affect one IMU or all of them.
- `battery_sag`: the pack voltage drops abnormally: a step down, or a sag much faster than the normal discharge of the flight.
- `rc_loss`: the RC receiver signal is lost.

## What counts

- Many logs are clean. A clean log gets an empty list. A false alarm is as bad as a missed fault, so report a fault only when you can point to specific evidence in the data.
- A log can hold zero, one or several faults. Do not assume a number.
- Faults can be weak, gradual, or limited to one of several redundant sensors. Faults are temporary: a signal that is odd for the whole flight in the same way is background, not a fault.
- Wind, turbulence, sensor noise, take-off, landing, turns and speed changes are normal. Small imperfections that are spread over the whole flight are normal too. A fault is a change that starts at some moment in flight and that normal flight does not explain. Use the earlier part of the same flight as the reference for "normal". Check whether a suspected change lines up with a manoeuvre (a turn, a climb, a mode change, a throttle change) before you call it a fault.
- Name the root cause, not its symptoms. One event gets one prediction with one class. For example, when the navigation filter's innovations rise because the GPS position is wrong, report `gps_glitch` and nothing else. When a sensor disagrees with the others, decide which sensor is the odd one from the physics, not by counting sensors.
- Altitude: the autopilot holds height on the barometer. When the barometers drift, the vehicle really climbs or sinks to follow them. The barometer altitude then stays near the target, while the GPS altitude and the GPS vertical speed move together and agree with each other (a real, smooth change of height). That is a `baro` fault, even when all barometers agree with each other. When the GPS altitude is wrong, it changes without a matching GPS vertical speed (often as a step), and the vehicle does not really move. That is a `gps_glitch`.
- A constant sensor offset that lasts for a while shows as a step at its start and an opposite step at its end. In between, the navigation filter adapts and the disagreement fades. Two opposite jumps of similar size some seconds apart are one event: the first jump is the onset, the second is the end. Do not report the return jump as a second fault.
- `onset_s` is the time the fault started, in seconds since boot (`TimeUS / 1e6`), which is the `t` of `log.get(...)`. Give the first moment the affected signal leaves its normal behaviour, not the later moment when the autopilot reacted or printed a message. For a gradual fault, give the start of the ramp as well as you can see it.
- `end_s` is when the signal returned to normal, or null.

## How to work

1. Start with `print(log.summary())`, the text messages (`log.messages()`), the error and event records (`ERR`, `EV`), the mode changes and the arm and disarm times. Work only inside the armed part of the flight.
2. Screen every sensor group over the whole armed flight in time bins of a few seconds, then look closer where something changes. Cover all of these, even after you have found one candidate:
   - GPS: fix status, satellites, record timing (gaps between records, records per bin), position against speed (a position step larger than the reported speed allows), GPS altitude against barometer altitude, reported accuracy.
   - Navigation filter (`XKF3` innovations, `XKF4` test ratios for velocity, position, height, compass; several cores): which measurement the filter starts to disagree with, and when.
   - Barometers: each instance, the difference between instances, each against GPS altitude and against the filter's altitude, and repeated identical values.
   - Compasses: each instance, the field length, the difference between instances, and whether a change follows the battery current.
   - Vibration (`VIBE`) and raw accelerometers (`IMU`) for each IMU, and the difference between IMUs.
   - Battery: voltage against time and against current, and the rate of the voltage fall in each part of the flight.
   - RC input and radio failsafe records.
3. For each candidate, compare the numbers before, during and after, and state the size of the change against the normal scatter earlier in the flight. Keep it only if the change is clear against that scatter. Then find the onset with a fine time step.
4. Before you answer, challenge each candidate once: could a manoeuvre, the landing, or ordinary noise produce it? Is it a symptom of another candidate? Drop what does not survive.

Prefer a few larger tool calls that print compact tables over many small ones. Use at most about 25 tool calls.

## Answer format

End your final message with one JSON object in a ```json block and nothing after it:

```json
{"predictions": [
  {"fault_class": "<class name>", "onset_s": <number>, "end_s": <number or null>, "confidence": <number>, "evidence": "one or two sentences with the numbers"}
]}
```

For a clean log: `{"predictions": []}`. `fault_class` must be one of the seven names above. `onset_s` is a number. `end_s` is a number or null. `confidence` is between 0 and 1.
