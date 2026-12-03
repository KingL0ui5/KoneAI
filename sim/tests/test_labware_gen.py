"""Labware generator: every kind compiles from primitives, matches its published size and behaves in physics."""

import mujoco
import numpy as np
import pytest

from kone_sim.labware_gen import labware_mjcf, slot_names, standalone_mjcf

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
        assert np.allclose(_site(model, data, "lw/opening"), [POS[0], POS[1], h], atol=1e-6)
    for g in range(model.ngeom):
        name = model.geom(g).name
        if name == "floor":
            continue
        assert name.startswith("lw/") and int(model.geom_type[g]) in (BOX, CYLINDER)
        visible = model.geom_group[g] == 1
        assert visible == (model.geom_contype[g] == 0 and model.geom_conaffinity[g] == 0)
        assert visible or (model.geom_group[g] == 3 and model.geom_rgba[g][3] == 0)
    assert model.nmesh == 0 and int((model.geom_group == 3).sum()) <= 5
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
    ball = f'<body name="ball" pos="0.012 0.007 0.045"><freejoint/><geom type="sphere" size="{radius}" mass="0.005"/></body>'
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
    assert model.ngeom == 384 + 4  # 384 <= 400 slots: wells are drawn (plus floor, base, deck, collider)
    lo, hi = _visible_bbox(model, data, "p384")
    assert np.allclose(hi - lo, spec["size_m"], atol=5e-4)
    for _ in range(200):
        mujoco.mj_step(model, data)
    assert np.all(np.isfinite(data.xpos))
    spec = _spec("well_plate", (0.12776, 0.08548, 0.0104), (32, 48, 0.00225, 0.0017, 0.005))
    model, data = _load([(spec, "p1536", (0, 0, 0))])
    assert model.nsite == 1536 and model.ngeom == 4  # above 400 slots only the top face is drawn
    lo, hi = _visible_bbox(model, data, "p1536")
    assert np.allclose(hi - lo, spec["size_m"], atol=5e-4)
