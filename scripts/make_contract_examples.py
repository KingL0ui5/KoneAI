"""Regenerate the offline contract examples in contracts/ from the code that produces them.

    uv run python scripts/make_contract_examples.py

bom, quote, servo_spec and validation_report examples come from live services and are saved by hand from the API.
labware_spec and labware_search are built from the standard sizes in labware_defaults.py, without a web lookup.
"""

from __future__ import annotations

import json
from pathlib import Path

from kone_api import labware
from kone_api.llm.generate import finish_brief, rule_brief
from kone_api.sim_client import create_session  # noqa: F401  (documents where session/v1 is produced)
from kone_sim.scene import ACTUATOR, ARM_ASSET, brief_to_scene
from kone_sim.station import StationSim

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"
DEMO_PROMPT = ("I run a 2,000 m² warehouse. We pack phone cases (15×8×2 cm), cable reels (10 cm across) and small boxes "
               "(12×10×6 cm) into shipping cartons. Sometimes also large boxes (40×30×30 cm).")


def write(name: str, obj: dict) -> None:
    (CONTRACTS / f"{name}.example.json").write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n")


def main() -> None:
    brief = finish_brief(rule_brief(DEMO_PROMPT), "rule_parser")
    scene = brief_to_scene(brief, scene_id="scene_demo")
    sim = StationSim(scene, session_id="sess_demo")
    sim.step()
    write("warehouse_brief", brief)
    write("scene", scene)
    write("asset", ARM_ASSET)
    write("sim_manifest", sim.manifest())
    write("sim_state", sim.state())
    write("sim_input", {"schema": "sim_input/v1", "session_id": "sess_demo", "events": [
        {"type": "drag", "body": "part_0", "target_pos": [0.1, 0.2, 0.85]}, {"type": "spawn", "item_id": "cable_reel"},
        {"type": "push", "body": "carton_0", "force": [5, 0, 0], "duration_s": 0.2}, {"type": "reset"}]})
    write("actuator_model", {
        "schema": "actuator_model/v1", "actuator_id": "sts3215_v1", "stall_torque_nm": ACTUATOR["force"],
        "position_gain": ACTUATOR["kp"], "velocity_gain": ACTUATOR["kv"], "joint_damping": ACTUATOR["damping"],
        "joint_frictionloss": ACTUATOR["frictionloss"], "joint_armature": ACTUATOR["armature"], "max_speed_rad_s": None,
        "gear_backlash_rad": None, "control_latency_s": None, "randomisation": None, "bench_measured": False,
        "sources": [{"field": "all non-null values", "retrieved_at": "2026-12-03T09:46:00Z",
                     "source_url": "https://github.com/google-deepmind/mujoco_menagerie/blob/main/robotstudio_so101/so101.xml"}]})
    plate = labware.default_spec("plate_96")
    write("labware_spec", plate)
    write("labware_search", {"query": "96 well plate", "assets": [labware.to_asset(plate)], "search_provider": "Keenable",
                             "searched": []})  # the shape labware.search returns when no page states a size
    print("wrote", sorted(p.name for p in CONTRACTS.glob("*.example.json")))


if __name__ == "__main__":
    main()
