"""The flight driver must do the same things before arming in clean and in faulted flights. No simulator is started."""
import pytest

pytest.importorskip("fcntl")  # triage.sitl runs on Linux only

from triage import holdout, sitl  # noqa: E402


class FakeSitl:
    def __init__(self, workdir, bin_sha256):
        self.workdir = workdir

    def stop(self):
        pass

    def log_file(self):
        return self.workdir


class FakeVehicle(sitl.Vehicle):
    """A clock that moves with every exchange, as the boot clock of the simulator does."""
    def __init__(self, _sitl):
        self.boot_s, self.armed, self.mode, self.texts, self.arm_attempts = 3.0, False, None, [], []
        FakeVehicle.last = self

    def start(self):
        pass

    def pump(self, timeout=0.2, want=None):
        self.boot_s += 0.1

    def get_param(self, name):
        self.boot_s += 0.3
        return 0.0

    def set_param(self, name, value):
        self.boot_s += 0.1

    def command(self, command, *params):
        if command == sitl.mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM:
            self.arm_attempts.append(round(self.boot_s, 6))
            self.armed = True

    def set_mode(self, mode):
        self.mode = mode
        self.armed = self.armed and mode != sitl.LAND

    def goto_local(self, north, east, alt):
        pass


def first_arming_attempt(monkeypatch, tmp_path, run):
    monkeypatch.setattr(sitl, "Sitl", FakeSitl)
    monkeypatch.setattr(sitl, "Vehicle", FakeVehicle)
    sitl.fly(run, tmp_path, {"sitl_bin_sha256": ""}, speedup=8, log=lambda _text: None)
    return FakeVehicle.last.arm_attempts[0]


def test_the_arm_time_does_not_depend_on_the_fault(monkeypatch, tmp_path):
    """In the published flights the first attempt came earlier or later with the number of fault parameters."""
    runs = holdout.build()["splits"]["holdout"]
    vibration = next(r for r in runs if r["fault"] and len(r["fault"]["params"]) == 4)
    step = next(r for r in runs if r["fault"] and len(r["fault"]["params"]) == 1)
    times = {first_arming_attempt(monkeypatch, tmp_path, dict(run, fault=fault))
             for run in (vibration, step) for fault in (vibration["fault"], step["fault"], None)}
    assert len(times) == 1 and times.pop() >= sitl.ARM_FROM_S


def test_a_setup_that_outlasts_the_fixed_arming_time_is_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(sitl, "ARM_FROM_S", 3.5)
    with pytest.raises(sitl.RunError, match="fixed first arming attempt"):
        first_arming_attempt(monkeypatch, tmp_path, holdout.build()["splits"]["holdout"][0])
