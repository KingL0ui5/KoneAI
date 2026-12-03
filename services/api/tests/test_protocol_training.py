"""Practice runs for a wet-lab bench: the stored protocol's transfers become the training env's ``transfers``."""

import asyncio

import httpx
import pytest

from kone_api import store
from kone_api.gpu import training, workers

SCENE_ID = "p_test_protocol_training"
BENCH = {"scene_id": SCENE_ID, "revision": 3, "objects": [
    {"instance_id": "plate_0", "asset_id": "labware_plate_96", "pose": {"pos": [0.2, 0.0, 0.75], "quat": [1, 0, 0, 0]}},
    {"instance_id": "rack_0", "asset_id": "labware_tube_rack", "pose": {"pos": [0.2, 0.2, 0.75], "quat": [1, 0, 0, 0]}},
]}


def tube(name, labware="tube_rack"):
    return {"labware": labware, "well": name}


def well(name, labware="reaction_plate"):
    return {"labware": labware, "well": name}


def move(src, dst, **extra):
    return {"action": "transfer", "from": src, "to": dst, **extra}


@pytest.fixture()
def protocols(monkeypatch, tmp_path):
    """The store's protocols, saved to a temporary file; the test's protocol is removed afterwards."""
    monkeypatch.setattr(store, "STORE_FILE", tmp_path / "store.json")
    table = store.store.setdefault("protocols", {})
    yield table
    table.pop(SCENE_ID, None)


def put(table, steps):
    table[SCENE_ID] = {"id": SCENE_ID, "plan": {"steps": steps}}


def test_unknown_scene_or_empty_plan_gives_no_transfers(protocols):
    assert training.protocol_transfers("p_no_such_protocol") == []
    assert training.protocol_transfers(None) == []
    protocols[SCENE_ID] = {"id": SCENE_ID}  # read, but no plan yet
    assert training.protocol_transfers(SCENE_ID) == []
    put(protocols, [])
    assert training.protocol_transfers(SCENE_ID) == []


def test_plate_wells_are_row_times_twelve_plus_column(protocols):
    put(protocols, [
        move(well("A1"), well("A12")),
        move(well("B8"), well("H12")),
        move(well("h1"), well("c03")),  # lower case and a zero-padded column are still wells
    ])
    assert training.protocol_transfers(SCENE_ID) == [[0, 1, 11, 1], [19, 1, 95, 1], [84, 1, 26, 1]]


def test_tubes_are_numbered_in_order_of_first_appearance(protocols):
    put(protocols, [
        move(tube("standard_stock"), well("B8")),
        move(tube("diluent"), tube("standard_1")),
        move(tube("standard_stock"), tube("standard_1")),  # names seen before keep their number
        move(tube("master_mix"), well("A1")),
        move(tube("sample_5"), tube("diluent")),  # a fifth name shares the first tube's place
    ])
    assert training.protocol_transfers(SCENE_ID) == [
        [0, 0, 19, 1], [1, 0, 2, 0], [0, 0, 2, 0], [3, 0, 0, 1], [0, 0, 1, 0]]


def test_names_that_are_not_plate_wells_are_tubes(protocols):
    put(protocols, [
        move(tube("I1"), tube("A13")),  # row I and column 13 are not on a 96-well plate
        move(tube("A0"), tube("")),
        move(tube("I1", labware="other_rack"), well("A2")),  # the same name on other labware is another tube
    ])
    assert training.protocol_transfers(SCENE_ID) == [[0, 0, 1, 0], [2, 0, 3, 0], [0, 0, 1, 1]]


def test_steps_that_are_not_transfers_are_skipped(protocols):
    put(protocols, [
        {"action": "mix", "from": tube("standard_stock"), "to": tube("standard_stock")},
        {"action": "seal", "labware": "reaction_plate"},
        move(tube("standard_stock"), well("C3"), volume_ul=2.0),
        {"action": "transfer", "from": tube("standard_stock")},  # no destination
        {"action": "transfer", "from": "standard_stock", "to": well("C4")},  # not a slot
        {"from": tube("water"), "to": well("D4")},  # a step without an action is a transfer
    ])
    assert training.protocol_transfers(SCENE_ID) == [[0, 0, 26, 1], [1, 0, 39, 1]]


def test_at_most_400_transfers(protocols):
    put(protocols, [move(tube("master_mix"), well("A1"))] * 450)
    assert training.protocol_transfers(SCENE_ID) == [[0, 0, 0, 1]] * 400


def _start_bench_run(monkeypatch, tmp_path):
    """``training.start`` for the bench scene against a fake worker: the run record and what the worker was sent."""
    monkeypatch.setattr(training, "ASSETS_DIR", tmp_path / "run_assets")
    monkeypatch.setattr(training, "active_runs", lambda: [])  # runs in the developer's own store do not count
    calls = []

    async def ensure():
        return {"status": "ready"}

    async def call(method, path, **kw):
        calls.append((method, path, kw))
        return httpx.Response(200, json={"run_id": kw["json"]["run_id"], "status": "queued"})

    monkeypatch.setattr(workers, "ensure", ensure)
    monkeypatch.setattr(workers, "call", call)

    async def go():
        rec = training.start(preset="pick_place_gpu", scene_id=SCENE_ID, scene=BENCH)
        await training._tasks[rec["run_id"]]
        return rec

    rec = asyncio.run(go())
    training.trainings.pop(rec["run_id"], None)
    return rec, calls


def test_bench_run_practises_the_stored_protocols_transfers(monkeypatch, tmp_path, protocols):
    put(protocols, [
        move(tube("standard_stock"), tube("standard_1")),
        {"action": "mix", "from": tube("standard_1"), "to": tube("standard_1")},
        move(tube("master_mix"), well("B8")),
        move(tube("standard_1"), well("B8")),
    ])
    moves = training.protocol_transfers(SCENE_ID)
    assert moves == [[0, 0, 1, 0], [2, 0, 19, 1], [1, 0, 19, 1]]

    rec, calls = _start_bench_run(monkeypatch, tmp_path)
    assert rec["preset"] == "protocol_gpu" and rec["scene_id"] == SCENE_ID and rec["status"] == "queued"
    assert rec["config"]["env_kwargs"]["transfers"] == moves
    assert "scene_file" not in rec["config"]["env_kwargs"]  # the bench scene itself is not uploaded
    assert rec["assets_dir"] is None and rec["scene_revision"] is None
    assert rec["config"]["total_timesteps"] == 120_000_000 and "n_envs" not in rec["config"]

    (method, path, kw), = calls  # no assets upload, only the run
    assert (method, path) == ("POST", "/runs")
    assert kw["json"]["preset"] == "protocol_gpu"
    assert kw["json"]["config"]["env_kwargs"] == {"transfers": moves}


def test_bench_run_without_a_stored_protocol_has_no_transfers(monkeypatch, tmp_path, protocols):
    assert training.protocol_transfers(SCENE_ID) == []
    rec, calls = _start_bench_run(monkeypatch, tmp_path)
    assert rec["preset"] == "protocol_gpu"
    assert "transfers" not in (rec["config"].get("env_kwargs") or {})
    (method, path, kw), = calls
    assert (method, path) == ("POST", "/runs")
    assert "transfers" not in (kw["json"]["config"].get("env_kwargs") or {})


def test_a_scene_with_items_still_trains_pick_and_place(monkeypatch, tmp_path, protocols):
    put(protocols, [move(tube("master_mix"), well("A1"))])
    monkeypatch.setattr(training, "ASSETS_DIR", tmp_path / "run_assets")
    monkeypatch.setattr(training, "active_runs", lambda: [])
    monkeypatch.setattr(training, "_spawn_submit", lambda run_id: None)
    scene = {**BENCH, "objects": [*BENCH["objects"], {"instance_id": "item_0_0", "asset_id": "item_0"}]}
    rec = training.start(preset="pick_place_gpu", scene_id=SCENE_ID, scene=scene)
    try:
        assert rec["preset"] == "pick_place_gpu" and rec["config"]["env_kwargs"] == {"scene_file": "scene.json"}
    finally:
        training.trainings.pop(rec["run_id"], None)
