"""Labware generator: every kind compiles from primitives, matches its published size and behaves in physics."""

import mujoco
import numpy as np
import pytest

from kone_sim.labware_gen import GRID_KINDS, MAX_DIVIDERS, OTHER_KINDS, ROUND_KINDS, labware_mjcf, slot_names, standalone_mjcf

BOX, CYLINDER = int(mujoco.mjtGeom.mjGEOM_BOX), int(mujoco.mjtGeom.mjGEOM_CYLINDER)


def _spec(kind, size, grid=None, sid=None):
    if grid:
        rows, cols, pitch, hole, depth = grid
        grid = {"rows": rows, "cols": cols, "pitch_m": pitch, "hole_diameter_m": hole, "depth_m": depth}
    return {"schema": "labware_spec/v1", "id": sid or f"labware_{kind}", "name": kind, "kind": kind, "size_m": list(size), "grid": grid,
            "source": {"url": "https://example.com", "title": "t", "retrieved_at": "2026-12-03T15:30:00Z", "method": "text"},
            "confidence": "read"}


PLATE = _spec("well_plate", (0.12771, 0.08543, 0.0141), (8, 12, 0.009, 0.00694, 0.01065), "labware_96_well_standard_microplate")
RACK = _spec("tube_rack", (0.205, 0.096, 0.060), (3, 6, 0.036, 0.017, None))
SPECS = {
    "well_plate": PLATE,
    "tube_rack": RACK,
    "tip_box": _spec("tip_box", (0.122, 0.080, 0.065), (8, 12, 0.009, None, None)),
    "box": _spec("box", (0.133, 0.133, 0.05), (9, 9, 0.0135, None, None)),
    "dish": _spec("dish", (0.09, 0.09, 0.015)),
    "beaker": _spec("beaker", (0.07, 0.07, 0.095)),
    "bottle": _spec("bottle", (0.086, 0.086, 0.18)),
    "tube": _spec("tube", (0.017, 0.017, 0.12)),
    "pipette": _spec("pipette", (0.06, 0.06, 0.26)),
    "instrument": _spec("instrument", (0.3, 0.25, 0.2)),
}
POS = (0.3, -0.2, 0.0)


def _load(pieces, **kw):
    model = mujoco.MjModel.from_xml_string(standalone_mjcf(pieces, **kw))
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)
    return model, data


def _visible_bbox(model, data, body):
    """World bounding box of a body's group-1 geoms (axis-aligned boxes and upright cylinders)."""
    bid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, body)
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for g in range(model.ngeom):
        if model.geom_bodyid[g] != bid or model.geom_group[g] != 1:
            continue
        s = model.geom_size[g]
        assert int(model.geom_type[g]) in (BOX, CYLINDER)
        half = s if int(model.geom_type[g]) == BOX else np.array([s[0], s[0], s[1]])
        lo, hi = np.minimum(lo, data.geom_xpos[g] - half), np.maximum(hi, data.geom_xpos[g] + half)
    return lo, hi


def _site(model, data, name):
    return data.site_xpos[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, name)]


@pytest.mark.parametrize("kind", list(SPECS))
def test_kind_compiles_steps_and_matches_size(kind):
    spec = SPECS[kind]
    model, data = _load([(spec, "lw", POS)])
    l, w, h = spec["size_m"]
    lo, hi = _visible_bbox(model, data, "lw")
    assert np.allclose(lo, [POS[0] - l / 2, POS[1] - w / 2, 0], atol=5e-4)
    assert np.allclose(hi, [POS[0] + l / 2, POS[1] + w / 2, h], atol=5e-4)
    grid = spec["grid"]
    names = slot_names(spec)
    assert len(names) == (grid["rows"] * grid["cols"] if grid else 0)
    assert model.nsite == (len(names) if grid else 1)
    if not grid:
        assert np.allclose(_site(model, data, "lw/top" if kind in OTHER_KINDS else "lw/opening"), [POS[0], POS[1], h], atol=1e-6)
    for g in range(model.ngeom):
        name = model.geom(g).name
        if name == "floor":
            continue
        assert name.startswith("lw/") and int(model.geom_type[g]) in (BOX, CYLINDER)
        visible = model.geom_group[g] == 1
        assert visible == (model.geom_contype[g] == 0 and model.geom_conaffinity[g] == 0)
        assert visible or (model.geom_group[g] == 3 and model.geom_rgba[g][3] == 0)
    assert model.nmesh == 0 and int((model.geom_group == 3).sum()) <= 5 + MAX_DIVIDERS
    for _ in range(200):
        mujoco.mj_step(model, data)
    assert np.all(np.isfinite(data.qpos)) and np.all(np.isfinite(data.xpos))


def test_plate_slots():
    names = slot_names(PLATE)
    assert names[:3] == ["A1", "A2", "A3"] and names[12] == "B1" and names[-1] == "H12" and len(names) == 96
    model, data = _load([(PLATE, "plate", (0, 0, 0))])
    h = PLATE["size_m"][2]
    assert np.allclose(_site(model, data, "plate/slot_A1"), [-0.0495, -0.0315, h], atol=1e-6)
    assert np.allclose(_site(model, data, "plate/slot_H12"), [0.0495, 0.0315, h], atol=1e-6)
    assert np.allclose(_site(model, data, "plate/slot_A2") - _site(model, data, "plate/slot_A1"), [0.009, 0, 0], atol=1e-6)
    assert np.allclose(_site(model, data, "plate/slot_B1") - _site(model, data, "plate/slot_A1"), [0, 0.009, 0], atol=1e-6)
    well = model.geom("plate/well_A1")
    assert np.isclose(well.size[0], 0.00347, atol=1e-6) and np.isclose(well.size[1] * 2, 0.01065, atol=1e-5)


def test_rack_slots_and_rows_beyond_z():
    assert slot_names(RACK) == [f"{r}{c}" for r in "ABC" for c in range(1, 7)]
    model, data = _load([(RACK, "rack", (0, 0, 0))])
    assert np.allclose(_site(model, data, "rack/slot_A1"), [-0.09, -0.036, 0.06], atol=1e-6)
    assert np.allclose(_site(model, data, "rack/slot_C6"), [0.09, 0.036, 0.06], atol=1e-6)
    names = slot_names(_spec("well_plate", (0.12771, 0.08543, 0.0104), (32, 48, 0.00225, None, None)))
    assert len(names) == 1536 and names[25 * 48] == "Z1" and names[26 * 48] == "AA1" and names[-1] == "AF48"


def test_movable_piece_rests_upright():
    model, data = _load([(PLATE, "plate", (0, 0, 0.02))], movable=True)
    assert model.njnt == 1 and model.joint("plate/free").type[0] == mujoco.mjtJoint.mjJNT_FREE
    assert 0.005 <= model.body("plate").mass[0] <= 2.0
    for _ in range(600):
        mujoco.mj_step(model, data)
    assert abs(data.qpos[2]) < 0.002 and np.allclose(data.qpos[:2], 0, atol=0.002)
    assert np.allclose(np.abs(data.qpos[3:7]), [1, 0, 0, 0], atol=0.01)
    assert np.abs(data.qvel).max() < 0.01


def test_rack_is_hollow():
    radius = 0.005
    ball = f'<body name="ball" pos="0.018 0 0.045"><freejoint/><geom type="sphere" size="{radius}" mass="0.005"/></body>'
    model, data = _load([(RACK, "rack", (0, 0, 0))], extra=ball)
    for _ in range(600):
        mujoco.mj_step(model, data)
    x, y, z = data.body("ball").xpos
    l, w, h = RACK["size_m"]
    assert abs(x) < l / 2 and abs(y) < w / 2
    assert radius + 0.002 < z < 0.02 < h
    assert np.abs(data.qvel).max() < 0.05


def test_two_pieces_share_a_model():
    model, data = _load([(PLATE, "plate_0", (0, 0, 0)), (PLATE, "plate_1", (0.2, 0, 0)), (RACK, "rack_0", (0, 0.2, 0))])
    assert model.nsite == 96 * 2 + 18
    assert np.allclose(_site(model, data, "plate_1/slot_A1") - _site(model, data, "plate_0/slot_A1"), [0.2, 0, 0], atol=1e-6)


def test_pose_and_determinism():
    quat = (0.70711, 0, 0, 0.70711)
    xml = labware_mjcf(PLATE, "p", (0.1, 0.2, 0.3), quat)
    assert xml == labware_mjcf(PLATE, "p", (0.1, 0.2, 0.3), quat) and "freejoint" not in xml and "mesh" not in xml
    model = mujoco.MjModel.from_xml_string(f"<mujoco><worldbody>{xml}</worldbody></mujoco>")
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)
    assert np.allclose(_site(model, data, "p/slot_A1"), [0.1 + 0.0315, 0.2 - 0.0495, 0.3 + 0.0141], atol=1e-5)


def test_bad_specs_raise():
    with pytest.raises(ValueError, match="labware_96_well_standard_microplate.*unknown kind"):
        labware_mjcf({**PLATE, "kind": "centrifuge"}, "x")
    with pytest.raises(ValueError, match="does not fit"):
        labware_mjcf({**PLATE, "grid": {**PLATE["grid"], "pitch_m": 0.012}}, "x")
    with pytest.raises(ValueError, match="does not fit"):
        slot_names({**RACK, "grid": {**RACK["grid"], "rows": 4}})
    with pytest.raises(ValueError, match="size_m"):
        labware_mjcf({**PLATE, "size_m": [0.1, 0.0, 0.01]}, "x")


def test_dense_plates_have_every_site():
    spec = _spec("well_plate", (0.12776, 0.08548, 0.0144), (16, 24, 0.0045, 0.0036, 0.0115))
    model, data = _load([(spec, "p384", (0, 0, 0))])
    assert model.nsite == 384 and slot_names(spec)[-1] == "P24"
    assert model.ngeom == 384 + 4  # 384 <= 400 slots: wells are drawn (plus the ground, base, deck, collider)
    lo, hi = _visible_bbox(model, data, "p384")
    assert np.allclose(hi - lo, spec["size_m"], atol=5e-4)
    for _ in range(200):
        mujoco.mj_step(model, data)
    assert np.all(np.isfinite(data.xpos))
    spec = _spec("well_plate", (0.12776, 0.08548, 0.0104), (32, 48, 0.00225, 0.0017, 0.005))
    model, data = _load([(spec, "p1536", (0, 0, 0))])
    assert model.nsite == 1536 and model.ngeom == 5  # above 400 slots one patch stands in for the wells
    lo, hi = _visible_bbox(model, data, "p1536")
    assert np.allclose(hi - lo, spec["size_m"], atol=5e-4)


def _settle(model, data, seconds=2.0):
    for _ in range(int(seconds / model.opt.timestep)):
        mujoco.mj_step(model, data)


def _up(data, body):
    return data.body(body).xmat.reshape(3, 3)[2, 2]


def test_specs_cover_every_kind():
    assert set(SPECS) == set(GRID_KINDS + ROUND_KINDS + OTHER_KINDS)


@pytest.mark.parametrize("kind", list(SPECS))
@pytest.mark.parametrize("with_grid", [True, False])
def test_dropped_piece_settles_upright_on_its_base(kind, with_grid):
    spec = {**SPECS[kind], "grid": (SPECS[kind]["grid"] or PLATE["grid"]) if with_grid else None}
    model, data = _load([(spec, "lw", (0, 0, 0.02))], movable=True)
    assert model.njnt == 1 and model.joint("lw/free").type[0] == mujoco.mjtJoint.mjJNT_FREE
    assert model.body("lw").name == "lw" and 0.002 <= model.body("lw").mass[0] <= (2.0 if kind in OTHER_KINDS else 0.5)
    if kind in OTHER_KINDS:
        assert slot_names(spec) == [] and model.nsite == 1 and model.site("lw/top").group[0] == 4
    assert set(model.geom_group[1:]) == {1, 3} and set(model.site_group) <= {4}
    _settle(model, data)
    assert abs(data.qpos[2]) < 0.001 and np.allclose(data.qpos[:2], 0, atol=0.002)
    assert _up(data, "lw") > 0.999 and np.abs(data.qvel).max() < 0.01


def test_masses_are_plausible():
    mass = lambda spec: mujoco.MjModel.from_xml_string(standalone_mjcf([(spec, "lw", (0, 0, 0))], movable=True)).body("lw").mass[0]  # noqa: E731
    assert 0.02 <= mass(PLATE) <= 0.08
    assert 0.03 <= mass(RACK) <= 0.3
    assert 0.004 <= mass(SPECS["tube"]) <= 0.015
    assert 0.05 <= mass(SPECS["beaker"]) <= 0.2
    assert 0.1 <= mass(SPECS["bottle"]) <= 0.5
    assert mass(_spec("box", (1.0, 1.0, 1.0))) == 2.0
    assert 1.8 <= mass(SPECS["pipette"]) <= 2.0  # a weighted stand: lighter ones fall to a 2 N push at the top
    assert 0.5 <= mass(SPECS["instrument"]) <= 2.0
    assert mass(_spec("instrument", (0.05, 0.05, 0.05))) == 0.5 and mass(_spec("instrument", (0.6, 0.5, 0.5))) == 2.0


@pytest.mark.parametrize("push", [(1, 0), (-1, 0), (0, 1), (0, -1), (0.7071, 0.7071)])
def test_pipette_stand_survives_a_push_at_its_top(push):
    h = SPECS["pipette"]["size_m"][2]
    model, data = _load([(SPECS["pipette"], "lw", (0, 0, 0))], movable=True)
    _settle(model, data, 0.5)
    lowest = 1.0
    for i in range(int(2.2 / model.opt.timestep)):
        data.qfrc_applied[:] = 0
        if i * model.opt.timestep < 0.2:  # 2 N sideways at the top of the pipette for 0.2 s
            top = data.body("lw").xpos + data.body("lw").xmat.reshape(3, 3) @ [0, 0, h]
            mujoco.mj_applyFT(model, data, np.array([2.0 * push[0], 2.0 * push[1], 0]), np.zeros(3), top, model.body("lw").id, data.qfrc_applied)
        mujoco.mj_step(model, data)
        lowest = min(lowest, _up(data, "lw"))
    assert lowest > 0.99 and _up(data, "lw") > 0.999 and abs(data.qpos[2]) < 0.001
    assert np.abs(data.qvel).max() < 0.01


def test_pipette_and_instrument_colliders():
    for kind, colliders in (("pipette", {"lw/col", "lw/col_column"}), ("instrument", {"lw/col"})):
        model, _ = _load([(SPECS[kind], "lw", (0, 0, 0))])
        assert {model.geom(g).name for g in range(model.ngeom) if model.geom_group[g] == 3} == colliders
        assert all(int(model.geom_type[model.geom(n).id]) == BOX for n in colliders)
    model, _ = _load([(SPECS["instrument"], "lw", (0, 0, 0))])
    assert np.allclose(model.geom("lw/col").size * 2, SPECS["instrument"]["size_m"])


CUBE = '<body name="cube" pos="{} {} {}"><freejoint/><geom type="box" size="0.01 0.01 0.01" mass="0.02"/></body>'


@pytest.mark.parametrize("movable", [False, True])
def test_small_box_rests_on_a_plate(movable):
    h = PLATE["size_m"][2]
    model, data = _load([(PLATE, "plate", (0, 0, 0))], movable=movable, extra=CUBE.format(0.01, 0.005, h + 0.03))
    _settle(model, data)
    x, y, z = data.body("cube").xpos
    assert abs(z - (h + 0.01)) < 0.001 and abs(x - 0.01) < 0.002 and abs(y - 0.005) < 0.002
    assert np.abs(data.qvel).max() < 0.01 and abs(data.body("plate").xpos[2]) < 0.001


def test_small_box_rests_on_a_bottle_cap():
    h = SPECS["bottle"]["size_m"][2]
    model, data = _load([(SPECS["bottle"], "bottle", (0, 0, 0))], extra=CUBE.format(0.002, 0, h + 0.03))
    _settle(model, data)
    assert abs(data.body("cube").xpos[2] - (h + 0.01)) < 0.001


@pytest.mark.parametrize("movable", [False, True])
@pytest.mark.parametrize("col,row", [(0, 0), (1, 1)])
def test_tube_dropped_into_a_rack_slot_stays_upright_in_it(movable, col, row):
    rack = _spec("tube_rack", (0.1276, 0.0856, 0.08), (2, 3, 0.04, 0.03, None))
    radius, length, (x, y) = 0.013, 0.115, ((col - 1) * 0.04, (row - 0.5) * 0.04)
    tube = (f'<body name="tube" pos="{x + 0.002} {y - 0.001} {0.08 + length / 2 + 0.01}"><freejoint/>'
            f'<geom type="cylinder" size="{radius} {length / 2}" mass="0.03"/></body>')
    model, data = _load([(rack, "rack", (0, 0, 0))], movable=movable, extra=tube)
    _settle(model, data)
    tx, ty, tz = data.body("tube").xpos
    assert abs(tx - x) < 0.008 and abs(ty - y) < 0.008  # inside its own slot
    assert abs(tz - (0.004 + length / 2)) < 0.001  # standing on the rack floor
    assert _up(data, "tube") > 0.99 and _up(data, "rack") > 0.999
    assert np.abs(data.qvel).max() < 0.02 and abs(data.body("rack").xpos[2]) < 0.001


def test_rack_and_box_partitions():
    cols = lambda spec: sum(n.startswith("lw/col_div") for n in _names(spec))  # noqa: E731
    assert cols(RACK) == 2 + 5 and cols(SPECS["box"]) == 8 + 8
    assert sum(n.startswith("lw/div") for n in _names(SPECS["box"])) == 16  # the box also shows them
    assert cols({**RACK, "grid": None}) == 0
    assert cols(_spec("tube_rack", (1.0, 1.0, 0.1), (20, 20, 0.04, None, None))) == 0  # too many: plain shell


def _names(spec):
    model, _ = _load([(spec, "lw", (0, 0, 0))])
    return [model.geom(g).name for g in range(model.ngeom)]


def test_looks():
    assert {"lw/body", "lw/neck", "lw/cap"} <= set(_names(SPECS["bottle"]))
    assert {"lw/tip", "lw/body", "lw/cap"} <= set(_names(SPECS["tube"]))
    assert sum(n.startswith("lw/tip_") for n in _names(SPECS["tip_box"])) == 96
    assert sum(n.startswith("lw/hole_") for n in _names(RACK)) == 18
    assert {"lw/base", "lw/post", "lw/handle", "lw/button", "lw/display", "lw/tip"} <= set(_names(SPECS["pipette"]))
    assert {"lw/body", "lw/lid", "lw/display", "lw/button_0", "lw/foot_3"} <= set(_names(SPECS["instrument"]))
    stack = _names(_spec("dish", (0.09, 0.09, 0.075)))
    assert sum(n.startswith("lw/lid_") for n in stack) == 5 and sum(n.startswith("lw/lid_") for n in _names(SPECS["dish"])) == 1
    model, _ = _load([({**SPECS["bottle"], "size_m": [0.11, 0.07, 0.18]}, "lw", (0, 0, 0))])
    assert np.isclose(model.geom("lw/body").size[0], 0.035)  # a round piece uses the smaller side as its diameter


def test_geom_counts_stay_modest():
    visible = lambda spec: int((_load([(spec, "lw", (0, 0, 0))])[0].geom_group == 1).sum())  # noqa: E731
    assert visible(PLATE) == 96 + 2 and visible(SPECS["tip_box"]) == 96 + 2
    assert all(visible(spec) <= 150 for spec in SPECS.values())
    assert all(visible({**spec, "grid": None}) <= 13 for spec in SPECS.values())


@pytest.mark.parametrize("kind", GRID_KINDS)
def test_plain_body_without_a_grid(kind):
    spec = {**SPECS[kind], "grid": None}
    model, data = _load([(spec, "lw", POS)])
    lo, hi = _visible_bbox(model, data, "lw")
    assert np.allclose(hi - lo, spec["size_m"], atol=5e-4)
    assert model.nsite == 0 and slot_names(spec) == [] and model.ngeom <= 12


def test_size_limits():
    for size in ([0.1, 0.1, 0.0005], [1.2, 0.3, 0.3], [0.0009, 0.05, 0.05]):
        for kind in ("box", "dish", "pipette", "instrument"):
            with pytest.raises(ValueError, match="between 0.001 m and 1 m"):
                labware_mjcf(_spec(kind, size), "x")
    for size in ([0.1, -0.1, 0.1], [0.1, 0.1], [float("nan"), 0.1, 0.1], ["a", 0.1, 0.1], None):
        with pytest.raises(ValueError, match="size_m must be three positive numbers"):
            labware_mjcf({**PLATE, "size_m": size}, "x")
    with pytest.raises(ValueError, match="unknown kind None"):
        labware_mjcf({**PLATE, "kind": None}, "x")
    for kind in SPECS:  # the smallest and largest allowed pieces still compile and rest
        for size in ((0.001, 0.001, 0.001), (1.0, 1.0, 1.0)):
            model, data = _load([(_spec(kind, size), "lw", (0, 0, 0.02))], movable=True)
            _settle(model, data, 1.0)
            assert abs(data.qpos[2]) < 0.001


def test_bad_grids_raise():
    grid = PLATE["grid"]
    for bad in ({"rows": 0}, {"rows": 8.0}, {"pitch_m": 0}, {"pitch_m": None}):
        with pytest.raises(ValueError, match="grid needs rows"):
            labware_mjcf({**PLATE, "grid": {**grid, **bad}}, "x")
    for bad in ({"depth_m": -0.01}, {"hole_diameter_m": -0.007}, {"hole_diameter_m": "wide"}):
        with pytest.raises(ValueError, match="must be a positive number or null"):
            labware_mjcf({**PLATE, "grid": {**grid, **bad}}, "x")
    with pytest.raises(ValueError, match="does not fit"):  # slot centres on the outline leave no room for a hole
        labware_mjcf({**PLATE, "size_m": [0.099, 0.08, 0.014]}, "x")


@pytest.mark.parametrize("kind", GRID_KINDS)
def test_holes_wider_than_the_pitch_are_clamped(kind):
    spec = SPECS[kind]
    pitch = spec["grid"]["pitch_m"]
    model, data = _load([({**spec, "grid": {**spec["grid"], "hole_diameter_m": 3 * pitch, "depth_m": 1.0}}, "lw", (0, 0, 0))])
    l, w, h = spec["size_m"]
    lo, hi = _visible_bbox(model, data, "lw")
    assert np.allclose(hi - lo, [l, w, h], atol=5e-4)
    for g in range(model.ngeom):
        if int(model.geom_type[g]) == CYLINDER:
            assert model.geom_size[g][0] < pitch / 2
    assert np.all(model.geom_size[1:, :2] > 0)


def test_dense_plates_build_quickly():
    import time
    for rows, cols, pitch, most in ((16, 24, 0.0045, 390), (32, 48, 0.00225, 4)):
        spec = _spec("well_plate", (0.12776, 0.08548, 0.0144), (rows, cols, pitch, None, None))
        start = time.perf_counter()
        model = mujoco.MjModel.from_xml_string(standalone_mjcf([(spec, "p", (0, 0, 0.02))], movable=True))
        assert time.perf_counter() - start < 1.0 and model.ngeom - 1 <= most
        data = mujoco.MjData(model)
        _settle(model, data, 1.0)
        assert abs(data.qpos[2]) < 0.001
