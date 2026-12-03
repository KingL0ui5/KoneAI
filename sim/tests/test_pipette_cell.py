"""The pipetting cell: the head reaches every position, a misplaced rack causes misses, and the liquid numbers add up."""

import json
from pathlib import Path

import pytest

from kone_sim.pipette_cell import cell_mjcf, position, run_plan

PLAN = json.loads((Path(__file__).resolve().parents[2] / "contracts" / "protocol.example.json").read_text(encoding="utf-8"))["plan"]


def test_scripted_controller_runs_the_dilution_series_cleanly():
    run = run_plan(PLAN)
    points = PLAN["dilution_series"]["points"]
    assert run["steps_run"] == 2 * points - 1 and run["metrics"]["missed"] == 0 and run["metrics"]["max_xy_error_mm"] < 0.05
    assert [s["error_pct"] for s in run["standards"]] == [0.0] * points  # no volume error set, so the series is exact
    assert run["standards"][-1]["simulated"] == pytest.approx(PLAN["dilution_series"]["dilution_factor"] ** -(points - 1))
    assert run["trajectory"][0][3] == pytest.approx(75, abs=1) and len(run["layout"]["plate"]["wells"]) == PLAN["totals"]["wells"]


def test_a_misplaced_rack_makes_the_tip_miss():
    near, far = run_plan(PLAN, labware_offset_mm=(1.0, 0.5)), run_plan(PLAN, labware_offset_mm=(2.5, 0.0))
    assert near["metrics"]["missed"] == 0 and 1.0 < near["metrics"]["max_xy_error_mm"] < 1.3
    assert far["metrics"]["missed"] > 0 and far["standards"][-1]["simulated"] == 0  # nothing reaches the last tube


def test_volume_error_compounds_and_repeatability_shows_up():
    run = run_plan(PLAN, systematic_pct=2.0)
    errors = [s["error_pct"] for s in run["standards"]]
    assert errors[0] == 0 and errors == sorted(errors) and errors[-1] > 10
    loose = run_plan(PLAN, repeatability_mm=0.5, seed=1)
    assert 0.05 < loose["metrics"]["max_xy_error_mm"] <= 0.51 and loose["metrics"]["missed"] == 0


def test_layout_matches_the_plate_standard():
    a1, a2 = position({"labware": "reaction_plate", "well": "A1"}, PLAN), position({"labware": "reaction_plate", "well": "A2"}, PLAN)
    assert a2[0] - a1[0] == pytest.approx(0.009) and "tip_end" in cell_mjcf()
