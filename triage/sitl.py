"""Fly one scripted Copter SITL mission and inject one labelled fault.

SITL is started through `scripts/sitl-up` of precision-landing-lab (pinned Copter 4.7.2
source commit, loopback-only MAVLink, no MAVProxy). That repository is a dependency,
not a copy: set PLL_DIR to a checkout at PLL_COMMIT. The pinned command comes from
`sitl-up --print`; only the SERIAL0 port differs (see class Sitl).

All times are autopilot boot time in seconds (MAVLink time_boot_ms), the same clock as
TimeUS in the DataFlash log.
"""
import fcntl
import hashlib
import os
import shlex
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from pymavlink import mavutil

PLL_COMMIT = "a206125b9f09b66d536fde887cad7e8ab346e018"
PLL_DIR = Path(os.environ.get("PLL_DIR", Path.home() / "sitl-triage-deps" / "precision-landing-lab"))
SITL_SRC = Path(os.environ.get("SITL_SRC_DIR", Path.home() / "src" / "ardupilot"))
GUIDED, LAND = 4, 9
FORCE_DISARM = 21196


class RunError(Exception):
    """The run did not produce a usable log."""


def check_dependencies():
    """Return provenance facts, or raise RunError when a dependency is not as pinned."""
    def git(path, *args):
        return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, check=False).stdout.strip()
    head = git(PLL_DIR, "rev-parse", "HEAD")
    if head != PLL_COMMIT:
        raise RunError(f"precision-landing-lab at {PLL_DIR} is {head or 'missing'}, expected {PLL_COMMIT}")
    if git(PLL_DIR, "status", "--porcelain", "--untracked-files=no"):
        raise RunError(f"precision-landing-lab at {PLL_DIR} has local changes")
    binary = SITL_SRC / "build" / "sitl" / "bin" / "arducopter"
    if not binary.exists():
        raise RunError(f"SITL binary not found: {binary}")
    return {
        "pll_commit": head,
        "sitl_src_commit": git(SITL_SRC, "rev-parse", "HEAD"),
        "sitl_bin_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
    }


def wall_power_online():
    """Ask the precision-landing-lab power guard. Unknown power blocks a run, as it does there."""
    sys.path.insert(0, str(PLL_DIR))
    try:
        from lab.power import default_source
        source = default_source()
        try:
            return getattr(source(), "value", None) == "online"
        finally:
            getattr(source, "close", lambda: None)()
    finally:
        sys.path.remove(str(PLL_DIR))


class Sitl:
    """One arducopter process on a private loopback port. Stops only the process it started.

    `sitl-up` always sends SERIAL0 to 127.0.0.1:14550, the port every precision-landing-lab run
    uses. Two simulators on that port cross-talk (it happened once: see the README). So this class
    asks `sitl-up --print` for the pinned command, which runs all the pin checks, and changes only
    the SERIAL0 port to one that it first proves is unused.
    """
    PORTS = range(14650, 14700)

    def __init__(self, workdir, bin_sha256):
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=False)
        self.lock = open(Path.home() / ".cache" / "sitl-triage.lock", "w")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RunError("another sitl-log-triage simulator is running (lock held)") from None
        self.port = self._free_port()
        env = dict(os.environ, SITL_WORKDIR=str(self.workdir), SITL_SRC_DIR=str(SITL_SRC),
                   # The WSL build has its own hash; sitl-up still checks the source commit and copter.parm.
                   SITL_BIN_SHA256=bin_sha256)
        printed = subprocess.run([str(PLL_DIR / "scripts" / "sitl-up"), "--print"], env=env, capture_output=True,
                                 text=True, check=False)
        lines = printed.stdout.strip().splitlines()
        if printed.returncode != 0 or len(lines) != 2 or not lines[0].startswith("cd "):
            raise RunError(f"sitl-up --print failed: {printed.stderr.strip() or printed.stdout.strip()}")
        command = shlex.split(lines[1])
        shared = "udpclient:127.0.0.1:14550"
        if command.count(shared) != 1 or command[command.index(shared) - 1] != "--serial0":
            raise RunError("sitl-up --print no longer has the expected --serial0 argument")
        command[command.index(shared)] = f"udpclient:127.0.0.1:{self.port}"
        self.command = command
        self.console = open(self.workdir / "sitl-console.log", "wb")
        self.process = subprocess.Popen(command, cwd=self.workdir, stdin=subprocess.DEVNULL, stdout=self.console,
                                        stderr=subprocess.STDOUT, start_new_session=True)

    def _free_port(self):
        for port in self.PORTS:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                probe.bind(("127.0.0.1", port))  # no SO_REUSEADDR: fails if anything holds the port
                return port
            except OSError:
                continue
            finally:
                probe.close()
        raise RunError("no free loopback UDP port for SITL")

    def stop(self):
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.console.close()
        self.lock.close()

    def log_file(self):
        logs = sorted((self.workdir / "logs").glob("*.BIN"))
        if not logs:
            raise RunError("SITL wrote no DataFlash log")
        return logs[-1]


class Vehicle:
    def __init__(self, sitl, stall_s=30.0):
        self.sitl = sitl
        self.stall_s = stall_s
        self.link = mavutil.mavlink_connection(f"udpin:127.0.0.1:{sitl.port}", source_system=255, source_component=190)
        self.peer = None
        self.boot_s = 0.0
        self.armed = False
        self.mode = None
        self.rel_alt = 0.0
        self.last_rx = time.monotonic()
        self.last_hb = 0.0
        self.texts = []

    def pump(self, timeout=0.2, want=None):
        """Receive one message, keep state current, send the GCS heartbeat. Return the message if it is `want`."""
        now = time.monotonic()
        if now - self.last_hb >= 1.0:
            self.link.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)
            self.last_hb = now
        msg = self.link.recv_match(blocking=True, timeout=timeout)
        if msg is None:
            if self.sitl.process.poll() is not None:
                raise RunError(f"SITL exited with code {self.sitl.process.returncode}")
            if time.monotonic() - self.last_rx > self.stall_s:
                raise RunError(f"no MAVLink for {self.stall_s:g} s")
            return None
        self.last_rx = time.monotonic()
        peer = getattr(self.link, "last_address", None)
        if self.peer is None:
            self.peer = peer
        elif peer != self.peer:
            raise RunError(f"a second MAVLink peer appeared on the private port: {peer} after {self.peer}")
        kind = msg.get_type()
        boot_ms = getattr(msg, "time_boot_ms", None)
        if boot_ms is not None and kind != "BAD_DATA":
            self.boot_s = max(self.boot_s, boot_ms / 1000.0)
        if kind == "HEARTBEAT" and msg.get_srcSystem() == 1 and msg.type != mavutil.mavlink.MAV_TYPE_GCS:
            self.armed = bool(msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
            self.mode = msg.custom_mode
        elif kind == "GLOBAL_POSITION_INT":
            self.rel_alt = msg.relative_alt / 1000.0
        elif kind == "STATUSTEXT":
            self.texts.append((round(self.boot_s, 2), msg.text))
        return msg if want and kind == want else None

    def wait_until(self, boot_s):
        while self.boot_s < boot_s:
            self.pump()

    def sleep(self, seconds):
        self.wait_until(self.boot_s + seconds)

    def start(self):
        deadline = time.monotonic() + 60
        while self.mode is None:
            self.pump(timeout=0.5)
            if time.monotonic() > deadline:
                raise RunError("no heartbeat from SITL")
        self.link.target_system, self.link.target_component = 1, 1
        self.link.mav.request_data_stream_send(1, 1, mavutil.mavlink.MAV_DATA_STREAM_ALL, 10, 1)
        while self.boot_s <= 0:
            self.pump()

    def get_param(self, name):
        for _ in range(5):
            self.link.mav.param_request_read_send(1, 1, name.encode(), -1)
            end = time.monotonic() + 1.0
            while time.monotonic() < end:
                msg = self.pump(timeout=0.1, want="PARAM_VALUE")
                if msg is not None and msg.param_id == name:
                    return msg.param_value
        raise RunError(f"parameter {name} not readable (wrong name for this firmware?)")

    def set_param(self, name, value):
        for _ in range(5):
            self.link.mav.param_set_send(1, 1, name.encode(), float(value), mavutil.mavlink.MAV_PARAM_TYPE_REAL32)
            end = time.monotonic() + 1.0
            while time.monotonic() < end:
                msg = self.pump(timeout=0.1, want="PARAM_VALUE")
                if msg is not None and msg.param_id == name and abs(msg.param_value - value) <= 1e-5 * abs(value):
                    return
        raise RunError(f"parameter {name} did not accept {value}")

    def command(self, command, *params):
        params = list(params) + [0] * (7 - len(params))
        self.link.mav.command_long_send(1, 1, command, 0, *params)

    def set_mode(self, mode):
        self.link.mav.set_mode_send(1, mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, mode)

    def goto_local(self, north, east, alt):
        self.link.mav.set_position_target_local_ned_send(
            0, 1, 1, mavutil.mavlink.MAV_FRAME_LOCAL_NED, 0b0000_1101_1111_1000,
            north, east, -alt, 0, 0, 0, 0, 0, 0, 0, 0)


# Boot time at which every flight starts the arming loop: it asks for GUIDED first and sends the first arm command at
# least 1 s later. An arming attempt starts the log and fixes the arm time, so it must not depend on the fault.
ARM_FROM_S = 15.0
RAMP_STEP_S = 0.2  # one parameter change for each GPS fix (5 Hz)


def fault_events(fault, onset, restore):
    """Return [(boot time, {parameter: value})] for one fault. The last event puts every parameter back.

    profile "step" (or none): the fault values at the onset, the earlier values at the end.
    profile "triangle": the parameters ramp from the earlier values to the fault values at half of
    the duration and back, in small steps, so the fault has no sharp edge.
    """
    duration = fault["duration_s"]
    if fault.get("profile", "step") == "step":
        return [(onset, dict(fault["params"])), (onset + duration, dict(restore))]
    if fault["profile"] != "triangle":
        raise RunError(f"unknown fault profile {fault['profile']}")
    steps = max(2, 2 * int(round(duration / RAMP_STEP_S / 2)))
    events = []
    for k in range(1, steps + 1):
        share = 1.0 - abs(2.0 * k / steps - 1.0)  # rises to 1 at the middle step, 0 at the last step
        values = {name: round(restore[name] + share * (peak - restore[name]), 9)
                  for name, peak in fault["params"].items()}
        events.append((onset + (k - 1) * duration / steps, dict(restore) if k == steps else values))
    return events


def fly(run, workdir, provenance, speedup=1, log=print):
    """Fly the manifest entry `run`. Return (path of the raw .BIN, flight record dict)."""
    mission, fault = run["mission"], run["fault"]
    sitl = Sitl(workdir, provenance["sitl_bin_sha256"])
    record = {"speedup": speedup, "outcome": "incomplete"}
    try:
        v = Vehicle(sitl)
        v.start()
        for name, value in run["nuisance"].items():
            v.set_param(name, value)
        # Copter 4.7 names, in m/s (earlier releases: WPNAV_SPEED and LAND_SPEED in cm/s).
        v.set_param("WP_SPD", mission["speed_cms"] / 100.0)
        v.set_param("LAND_SPD_MS", 1.0)
        if speedup != 1:
            v.set_param("SIM_SPEEDUP", speedup)
        # Only a faulted flight has values to restore, so its setup takes longer. The fixed wait below hides that: these
        # reads end before ARM_FROM_S, or the run is refused.
        restore = {name: v.get_param(name) for name in (fault["params"] if fault else {})}
        record["restore"] = restore
        if v.boot_s >= ARM_FROM_S:
            raise RunError(f"setup ended at {v.boot_s:.1f} s, after the fixed start of arming at {ARM_FROM_S:g} s")
        v.wait_until(ARM_FROM_S)

        # Arm in GUIDED as soon as the pre-arm checks (EKF, GPS) allow it.
        deadline = v.boot_s + 120
        while not v.armed:
            if v.boot_s > deadline:
                raise RunError(f"could not arm: {v.texts[-3:]}")
            v.set_mode(GUIDED)
            v.sleep(1.0)
            if v.mode == GUIDED:
                v.command(mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 1)
                v.sleep(2.0)
        t_arm = v.boot_s
        v.command(mavutil.mavlink.MAV_CMD_NAV_TAKEOFF, 0, 0, 0, 0, 0, 0, mission["alt_m"])
        log(f"  armed at {t_arm:.1f} s boot time")

        side = mission["side_m"]
        corners = [(side, 0), (side, side), (0, side), (0, 0)]
        events = [(t_arm + 12 + i * mission["leg_s"], "leg", i) for i in range(20)]
        if fault:
            changes = fault_events(fault, t_arm + fault["onset_after_arm_s"], restore)
            events += [(when, "fault", (i, values)) for i, (when, values) in enumerate(changes)]
        t_land = t_arm + mission["flight_s"]
        events = sorted((e for e in events if e[0] < t_land), key=lambda e: e[0])

        for when, kind, arg in events:
            v.wait_until(when)
            if kind == "leg":
                north, east = corners[arg % 4]
                v.goto_local(north, east, mission["alt_m"])
            elif kind == "fault":
                index, values = arg
                if index == 0:
                    record["driver_onset_s"] = round(v.boot_s, 3)
                    log(f"  fault on at {v.boot_s:.1f} s")
                if index == len(changes) - 1:
                    record["driver_end_s"] = round(v.boot_s, 3)
                for name, value in values.items():
                    v.set_param(name, value)
        v.wait_until(t_land)
        record["mode_before_land"] = v.mode
        record["armed_before_land"] = v.armed
        v.set_mode(LAND)
        deadline = v.boot_s + 75
        while v.armed and v.boot_s < deadline:
            v.pump()
            if v.mode != LAND:
                v.set_mode(LAND)
                v.sleep(0.5)
        record["outcome"] = "landed" if not v.armed else "forced_disarm"
        if v.armed:
            v.command(mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 0, FORCE_DISARM)
        v.sleep(3.0)
        record.update(t_arm_s=round(t_arm, 3), t_end_s=round(v.boot_s, 3), statustext=v.texts[-40:])
    finally:
        sitl.stop()
    return sitl.log_file(), record
