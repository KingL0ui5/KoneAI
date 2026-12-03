import mujoco
import numpy as np
import pytest
from kone_sim.labware_gen import labware_mjcf, slot_names, standalone_mjcf

from kone_api.labware_defaults import DEFAULTS, KIND_DEFAULT

IDS = {"plate_96", "rack_50ml", "rack_15ml", "dish_stack", "tip_box", "beaker", "reagent_bottle", "transport_box", "tube_15ml",
       "pipette", "centrifuge_mini", "thermocycler", "vortex"}
KINDS = {"well_plate", "tube_rack", "tube", "tip_box", "dish", "beaker", "bottle", "box", "pipette", "instrument"}
NEW_KINDS = ("pipette", "instrument")  # the sim generator is gaining these; its tests are skipped until it accepts them
REQUIRED = {"name", "kind", "size_mm", "grid", "source_url", "source_title"}
OPTIONAL = {"stack", "volume_ml"}
GRID_KEYS = {"rows", "cols", "pitch_mm", "hole_diameter_mm", "depth_mm"}


def test_ids():
    assert set(DEFAULTS) == IDS


@pytest.mark.parametrize("item_id", sorted(IDS))
def test_entry(item_id):
    entry = DEFAULTS[item_id]
    assert REQUIRED <= set(entry) <= REQUIRED | OPTIONAL
    assert isinstance(entry["name"], str) and entry["name"]
    assert entry["kind"] in KINDS

    size = entry["size_mm"]
    assert len(size) == 3
    assert all(isinstance(v, (int, float)) and 0 < v < 1000 for v in size)

    url, title = entry["source_url"], entry["source_title"]
    assert url is None or url.startswith("https://")
    assert (url is None) == (title is None)

    if "stack" in entry:
        assert item_id == "dish_stack" and isinstance(entry["stack"], int) and entry["stack"] > 0
    if "volume_ml" in entry:
        assert isinstance(entry["volume_ml"], float) and entry["volume_ml"] > 0


@pytest.mark.parametrize("item_id", sorted(IDS))
def test_grid(item_id):
    entry = DEFAULTS[item_id]
    grid = entry["grid"]
    if grid is None:
        return
    assert set(grid) == GRID_KEYS
    assert isinstance(grid["rows"], int) and grid["rows"] > 0
    assert isinstance(grid["cols"], int) and grid["cols"] > 0
    assert grid["pitch_mm"] > 0
    for key in ("hole_diameter_mm", "depth_mm"):
        assert grid[key] is None or grid[key] > 0
    if grid["hole_diameter_mm"] is not None:
        assert grid["hole_diameter_mm"] <= grid["pitch_mm"]
    if grid["depth_mm"] is not None:
        assert grid["depth_mm"] <= entry["size_mm"][2]
    assert (grid["cols"] - 1) * grid["pitch_mm"] < entry["size_mm"][0]
    assert (grid["rows"] - 1) * grid["pitch_mm"] < entry["size_mm"][1]


def test_kind_default():
    assert set(KIND_DEFAULT) == KINDS
    for kind, item_id in KIND_DEFAULT.items():
        assert DEFAULTS[item_id]["kind"] == kind


def test_new_kinds_have_no_grid_and_a_pipette_is_tallest():
    for item_id, entry in DEFAULTS.items():
        if entry["kind"] in NEW_KINDS:
            assert entry["grid"] is None and entry["source_url"]
    length, width, height = DEFAULTS["pipette"]["size_mm"]
    assert height > length >= width >= 50


def _spec(item_id):
    entry = DEFAULTS[item_id]
    if entry["kind"] in NEW_KINDS:
        try:
            labware_mjcf({"schema": "labware_spec/v1", "id": item_id, "name": entry["name"], "kind": entry["kind"],
                          "size_m": [v / 1000 for v in entry["size_mm"]], "grid": None}, item_id)
        except ValueError:
            pytest.skip(f"kone_sim.labware_gen does not build a {entry['kind']} yet")
    grid = entry["grid"] and {key.replace("_mm", "_m"): value / 1000 if key.endswith("_mm") and value is not None else value
                              for key, value in entry["grid"].items()}
    return {"schema": "labware_spec/v1", "id": item_id, "name": entry["name"], "kind": entry["kind"],
            "size_m": [v / 1000 for v in entry["size_mm"]], "grid": grid}


MASS_KG = {"plate_96": (0.02, 0.08), "rack_50ml": (0.03, 0.3), "rack_15ml": (0.03, 0.3), "dish_stack": (0.03, 0.15), "tip_box": (0.05, 0.25),
           "beaker": (0.05, 0.2), "reagent_bottle": (0.15, 0.5), "transport_box": (0.03, 0.2), "tube_15ml": (0.004, 0.015),
           "pipette": (0.02, 2.0), "centrifuge_mini": (0.2, 20.0), "thermocycler": (0.2, 20.0), "vortex": (0.2, 20.0)}


@pytest.mark.parametrize("item_id", sorted(IDS))
def test_generator_builds_entry(item_id):
    spec = _spec(item_id)
    grid = spec["grid"]
    assert len(slot_names(spec)) == (grid["rows"] * grid["cols"] if grid else 0)
    model = mujoco.MjModel.from_xml_string(standalone_mjcf([(spec, item_id, (0, 0, 0))]))
    assert model.njnt == 0 and model.nmesh == 0 and "freejoint" not in labware_mjcf(spec, item_id)
    assert int((model.geom_group == 1).sum()) <= 150 and int((model.geom_group == 3).sum()) <= 25
    assert set(model.geom_group[1:]) == {1, 3} and set(model.site_group) == {4}


@pytest.mark.parametrize("item_id", sorted(IDS))
def test_entry_dropped_on_a_table_settles_upright(item_id):
    model = mujoco.MjModel.from_xml_string(standalone_mjcf([(_spec(item_id), item_id, (0, 0, 0.02))], movable=True))
    data = mujoco.MjData(model)
    assert model.joint(f"{item_id}/free").type[0] == mujoco.mjtJoint.mjJNT_FREE
    low, high = MASS_KG[item_id]
    assert low <= model.body(item_id).mass[0] <= high
    for _ in range(1000):  # 2 s
        mujoco.mj_step(model, data)
    assert abs(data.qpos[2]) < 0.001 and np.allclose(data.qpos[:2], 0, atol=0.002)
    assert data.body(item_id).xmat.reshape(3, 3)[2, 2] > 0.999 and np.abs(data.qvel).max() < 0.01


TABLE_IDS = sorted(i for i in IDS if DEFAULTS[i]["kind"] not in NEW_KINDS)  # nine pieces on a 3 x 3 grid of 0.2 m


def test_all_entries_share_a_table():
    pieces = [(_spec(item_id), item_id, ((i % 3 - 1) * 0.2, (i // 3 - 1) * 0.2, 0.02)) for i, item_id in enumerate(TABLE_IDS)]
    model = mujoco.MjModel.from_xml_string(standalone_mjcf(pieces, movable=True))
    data = mujoco.MjData(model)
    for _ in range(1000):
        mujoco.mj_step(model, data)
    assert model.ngeom < 450 and np.abs(data.qvel).max() < 0.01
    assert all(abs(data.body(item_id).xpos[2]) < 0.001 for item_id in TABLE_IDS)
