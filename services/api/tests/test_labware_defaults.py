import pytest

from kone_api.labware_defaults import DEFAULTS, KIND_DEFAULT

IDS = {"plate_96", "rack_50ml", "rack_15ml", "dish_stack", "tip_box", "beaker", "reagent_bottle", "transport_box", "tube_15ml"}
KINDS = {"well_plate", "tube_rack", "tube", "tip_box", "dish", "beaker", "bottle", "box"}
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
