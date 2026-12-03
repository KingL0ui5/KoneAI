"""The Robot Pack zip (``export/v1``), built from the frozen scene of a paid job and the report it passed."""

from __future__ import annotations

import csv
import io
import json
import zipfile

from kone_api.bom import build_bom, servo_spec
from kone_sim.scene import ACTUATOR, scene_to_mjcf


async def build_pack(job: dict, report: dict) -> bytes:
    scene = job["scene"]
    p = scene["robot"]["params"]
    b = await build_bom(scene)
    spec = await servo_spec()
    rows = io.StringIO()
    w = csv.writer(rows)
    w.writerow(["line", "part", "qty", "unit_price_eur", "price_confidence", "supplier", "source_url", "retrieved_at"])
    for l in b["lines"]:
        w.writerow([l["line"], l["part"], l["qty"], None if l.get("unit_price_cents") is None else l["unit_price_cents"] / 100,
                    l["price_confidence"], l.get("supplier"), l.get("source_url"), l.get("retrieved_at")])
    tests = "\n".join(f"- {t['test_id']}: {t['value']} (needed {t['threshold']}, {'pass' if t['pass'] else 'FAIL'})" for t in report["tests"])
    srcs = "\n".join(f"- {r['stall_torque_kg_cm']} kg·cm at {r.get('stall_torque_voltage_v')} V: {r['source_url']} (read {r['retrieved_at']})"
                     for r in spec.get("readings", []))
    readme = f"""# Robot Pack ({job['job_id']})

SO-101-class arm, upper arm {p['upper_arm_length']} m, forearm {p['forearm_length']} m, six Feetech STS3215 servos (12 V).

**Status: simulation-validated only. Not tested on hardware, not a safety certificate.**

## Simulation test report ({report['episodes_per_test']} runs per test)
{tests}

Controller tested: `{report['controller']}` (scripted motion planner). Grasping in simulation uses a grasp-assist
constraint, so finger grip is not yet validated. No trained policy (`policy.onnx`) is included in this pack yet.

## Motor model
The simulation uses a stall torque of {ACTUATOR['force']} N·m. Web sources read through Keenable:
{srcs or '- none could be read'}

## Contents
- `robot.xml`: the MuJoCo model of your packing station and robot
- `bom.json`, `bom.csv`: parts with prices and source links found via Keenable (prices as of {b.get('prices_as_of')})
- `validation_report.json`, `scene.json`, `policy_meta.json`, `servo_spec.json`, `build_instructions.md`
"""
    build = f"""# Build instructions (draft)

1. Print the upper arm link ({p['upper_arm_length']} m) and forearm link ({p['forearm_length']} m). STL files are not generated yet.
2. Assemble base, shoulder, elbow, wrist and gripper following the SO-101 guide: https://huggingface.co/docs/lerobot/so101
3. Stick the two AprilTag labels on the tote (id 3) and the carton (id 7).
4. Run the setup check (calibration wizard: not included yet).
"""
    meta = {"joint_order": ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"], "control_hz": 50,
            "controller": report["controller"], "onnx_included": False, "actuator_model": {"id": "sts3215_v1", **ACTUATOR}}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in [("README.md", readme), ("build_instructions.md", build), ("robot.xml", scene_to_mjcf(scene)),
                              ("scene.json", json.dumps(scene, indent=1)), ("bom.json", json.dumps(b, indent=1)), ("bom.csv", rows.getvalue()),
                              ("validation_report.json", json.dumps(report, indent=1)), ("policy_meta.json", json.dumps(meta, indent=1)),
                              ("servo_spec.json", json.dumps(spec, indent=1))]:
            z.writestr(name, content)
    return buf.getvalue()
