"""Tests of the version 3 manifest, the ramp profile and the label times. All inputs are SYNTHETIC."""
import copy

from tests import synth
from triage import dflog, faults_v3, manifest, manifest_v3, sitl


def test_version_3_plan_has_the_registered_sizes_and_weights():
    built = manifest_v3.build()
    sizes = {split: len(runs) for split, runs in built["splits"].items()}
    assert sizes == {"pilot": 12, "dev": 36, "test": 54, "test_ext": 54}
    for split, runs in built["splits"].items():
        faulted = [r["fault"]["class"] for r in runs if r["fault"]]
        assert len(runs) - len(faulted) == faults_v3.CLEAN[split]
        assert {c: faulted.count(c) for c in faults_v3.CLASSES} == faults_v3.COUNTS[split]
        # GPS and compass classes carry the most runs; no class is dropped.
        assert all(count >= 1 for count in faults_v3.COUNTS[split].values())
    dev = faults_v3.COUNTS["dev"]
    assert dev["gps_glitch"] + dev["gps_loss"] + dev["compass"] > sum(dev.values()) / 2


def test_the_reserve_block_continues_the_cell_order_and_has_its_own_seeds():
    built = manifest_v3.build()["splits"]
    assert not {r["seed"] for r in built["test"]} & {r["seed"] for r in built["test_ext"]}

    def cells(split, fault_class):
        return sorted((r["fault"]["variant"], r["fault"]["severity"]) for r in built[split]
                      if r["fault"] and r["fault"]["class"] == fault_class)

    # gps_loss has 5 cells in its plan and 5 test faults, so the reserve block starts again at the top.
    assert cells("test", "gps_loss") == cells("test_ext", "gps_loss")
    # battery_sag has 4 cells and 4 test faults; compass has 9 cells and 9 test faults.
    both = cells("test", "compass") + cells("test_ext", "compass")
    assert len(both) == 18 and len(set(both)) == 9


def test_trivial_cells_are_thinned_but_present_in_dev():
    dev = [r["fault"] for r in manifest_v3.build()["splits"]["dev"] if r["fault"]]
    cells = [(f["class"], f["variant"]) for f in dev]
    assert cells.count(("gps_loss", "disable")) == 1
    assert cells.count(("battery_sag", "step")) == 1


def test_version_3_is_deterministic_and_does_not_reuse_version_2_seeds():
    assert manifest.dumps(manifest_v3.build()) == manifest.dumps(manifest_v3.build())
    v2 = {r["seed"] for runs in manifest.build()["splits"].values() for r in runs}
    v3 = {r["seed"] for runs in manifest_v3.build()["splits"].values() for r in runs}
    assert not v2 & v3


def test_every_fault_parameter_is_a_simulator_parameter_that_blinding_removes():
    for runs in manifest_v3.build()["splits"].values():
        for run in runs:
            assert all(name.startswith("SIM_") for name in run["nuisance"])
            if run["fault"]:
                assert all(name.startswith("SIM_") for name in run["fault"]["params"])
                assert run["fault"]["profile"] in ("step", "triangle")


def test_a_calibration_round_changes_magnitudes_and_nothing_else(monkeypatch):
    before = manifest_v3.build()
    scaled = {key: {s: m * 2 for s, m in table.items()} for key, table in faults_v3.SEVERITY.items()}
    monkeypatch.setattr(faults_v3, "SEVERITY", scaled)
    monkeypatch.setattr(faults_v3, "CALIBRATION_ROUND", faults_v3.CALIBRATION_ROUND + 1)
    after = manifest_v3.build()

    def plan(built):
        runs = copy.deepcopy([r for split in built["splits"].values() for r in split])
        for run in runs:
            if run["fault"]:
                run["fault"]["param_names"] = sorted(run["fault"].pop("params"))
                run["fault"].pop("magnitude")
        return runs

    assert plan(before) == plan(after)
    assert before["severity"] != after["severity"]


def test_an_unfrozen_manifest_allows_only_the_pilot_split(monkeypatch):
    monkeypatch.setattr(faults_v3, "FROZEN", False)
    assert manifest_v3.allowed_splits() == ("pilot",) and manifest_v3.tag().startswith("v3-cal")
    monkeypatch.setattr(faults_v3, "FROZEN", True)
    assert manifest_v3.tag() == "v3" and "dev" in manifest_v3.allowed_splits()


def test_scoring_joins_the_two_halves_of_a_doubled_test_split(tmp_path):
    import json

    from triage import evaluate
    for split, log_id in (("test", "aaa"), ("test_ext", "bbb")):
        (tmp_path / split / "labels").mkdir(parents=True)
        (tmp_path / split / "labels" / f"{log_id}.json").write_text(json.dumps(
            {"log_id": log_id, "run_id": f"v3-{split}-000", "faults": [], "flight": {"t_arm_s": 1.0, "t_end_s": 60.0}}))
    labels, blind_dirs = evaluate.load_splits(tmp_path, "test,test_ext")
    assert sorted(labels) == ["aaa", "bbb"] and len(blind_dirs) == 2
    assert sorted(evaluate.load_splits(tmp_path, "test")[0]) == ["aaa"]


def test_step_profile_has_one_change_out_and_one_back():
    fault = {"params": {"SIM_RC_FAIL": 1}, "duration_s": 10.0}
    assert sitl.fault_events(fault, 50.0, {"SIM_RC_FAIL": 0.0}) == [(50.0, {"SIM_RC_FAIL": 1}), (60.0, {"SIM_RC_FAIL": 0.0})]


def test_triangle_profile_ramps_to_the_peak_and_back_without_a_sharp_edge():
    peak = 5.4e-05
    fault = {"params": {"SIM_GPS1_GLTCH_X": peak}, "profile": "triangle", "duration_s": 10.0}
    events = sitl.fault_events(fault, 50.0, {"SIM_GPS1_GLTCH_X": 0.0})
    times = [t for t, _ in events]
    values = [v["SIM_GPS1_GLTCH_X"] for _, v in events]
    assert times[0] == 50.0 and times == sorted(times) and times[-1] < 60.0
    assert values[-1] == 0.0 and all(v != 0.0 for v in values[:-1])
    assert abs(max(values) - peak) < 1e-9
    steps = [abs(b - a) for a, b in zip([0.0] + values, values)]
    assert max(steps) <= peak / (len(events) / 2) + 1e-9   # every change is one small step


def test_change_times_gives_the_first_change_and_the_last_return_of_a_ramp():
    ramp = [(40.0 + 0.2 * k, "SIM_GPS1_GLTCH_X", v) for k, v in enumerate([1e-5, 2e-5, 3e-5, 2e-5, 1e-5, 0.0])]
    raw = synth.flight(sim_parms=[(1.0, "SIM_GPS1_GLTCH_X", 0.0)] + ramp)
    onset, end = dflog.change_times(raw, {"SIM_GPS1_GLTCH_X": 0.0}, after_s=30.0)
    assert abs(onset - 40.0) < 1e-6 and abs(end - 41.0) < 1e-6


def test_change_times_ignores_records_before_arming_and_agrees_with_fault_times_on_a_step():
    parms = [(1.0, "SIM_BATT_CAP_AH", 0.0), (5.0, "SIM_BATT_CAP_AH", 4.5),   # default, then the nuisance value
             (61.5, "SIM_BATT_CAP_AH", 0.4), (73.25, "SIM_BATT_CAP_AH", 4.5)]
    raw = synth.flight(sim_parms=parms)
    assert dflog.change_times(raw, {"SIM_BATT_CAP_AH": 4.5}, after_s=30.0) == dflog.fault_times(
        raw, {"SIM_BATT_CAP_AH": 0.4})


def test_change_times_has_no_end_while_a_parameter_is_still_away():
    raw = synth.flight(sim_parms=[(61.5, "SIM_BARO_DRIFT", 0.2), (61.5, "SIM_BAR2_DRIFT", 0.2),
                                  (70.0, "SIM_BARO_DRIFT", 0.0)])
    onset, end = dflog.change_times(raw, {"SIM_BARO_DRIFT": 0.0, "SIM_BAR2_DRIFT": 0.0}, after_s=30.0)
    assert abs(onset - 61.5) < 1e-6 and end is None
