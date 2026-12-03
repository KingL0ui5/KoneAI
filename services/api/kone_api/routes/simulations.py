"""Scenes, live sim sessions and the free pre-purchase validation run."""

from __future__ import annotations

import asyncio
import json
import re
import uuid

import httpx
from fastapi import APIRouter, HTTPException

import kone_sim.scene
from kone_api import config, sim_client
from kone_api.llm.generate import finish_brief
from kone_api.jobs import orders
from kone_api.store import briefs, now, reports, save, scenes, store
from kone_sim.robots import SO101, menu, robot_spec
from kone_sim.scene import ACTUATOR, ARM_ASSET, apply_layout, brief_to_scene, max_reach, mjcf_sha256

router = APIRouter(prefix="/api")
_validating: dict[str, asyncio.Task] = {}
DEFAULT_ROBOT = "robotstudio_so101"  # the built-in arm; scene["robot"]["model"] is absent when it is selected


def supported_robots() -> list[str]:
    """The arms the sim can run right now. Asked on every request, so a sim without the swap still works."""
    return list(getattr(kone_sim.scene, "supported_robots", lambda: [DEFAULT_ROBOT])())


def get_scene(scene_id: str) -> dict:
    scene = scenes.get(scene_id or "")
    if not scene:
        raise HTTPException(404, "unknown scene")
    return scene


def _robot_card(scene: dict) -> dict:
<<<<<<< HEAD
    """What the website shows about the scene's robot, plus the robots the customer can switch to."""
    spec = robot_spec(scene["robot"].get("asset_id"))
    card = {"asset_id": spec.asset_id, "name": spec.name, "role": spec.role, "note": spec.note, "robots": menu()}
    if spec.asset_id != SO101:
        return card
    p = scene["robot"]["params"]
    return {**card, "params": p, "reason": scene["robot"]["params_reason"], "reach_m": round(max_reach(p), 3),
            "actuator": {"id": "sts3215_v1", **ACTUATOR},
=======
    """Link lengths and reach describe the built-in arm; for another model they are what the brief would have got."""
    robot = scene["robot"]
    p = robot.get("params") or {k: v["value"] for k, v in ARM_ASSET["params"].items()}
    return {"model": robot.get("model") or DEFAULT_ROBOT, "params": p, "reason": robot.get("params_reason", ""),
            "reach_m": round(max_reach(p), 3), "actuator": {"id": "sts3215_v1", **ACTUATOR},
>>>>>>> c1c92949adb08cd4727682f9d220ca9afbb0e3c6
            "presets": ARM_ASSET["params"]}


@router.get("/robots")
async def list_robots():
    return {"robots": supported_robots(), "default": DEFAULT_ROBOT}


@router.post("/scene")
async def make_scene(body: dict):
    """Build (or rebuild, bumping the revision) the scene for a brief. The id may be chosen by the client."""
    brief = finish_brief(body["brief"], body["brief"].get("source", "edited"))
    if not any(i["accepted"] for i in brief["items"]):
        raise HTTPException(422, "No item fits this robot (2 to 15 cm, up to 500 g).")
    scene_id = str(body.get("scene_id") or f"scene_{uuid.uuid4().hex[:6]}")
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,40}", scene_id):
        raise HTTPException(422, "bad scene id")
    old = scenes.get(scene_id)
    try:
        # No robot named: keep the one this scene already has.
        robot = robot_spec(body.get("robot") or (old or {}).get("robot", {}).get("asset_id"))
        scene = brief_to_scene(brief, scene_id=scene_id, revision=old["revision"] + 1 if old else 1, robot=robot.asset_id)
        mjcf_sha256(scene)  # compile now, so a robot whose model is not installed is refused here
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    scenes[scene_id], briefs[scene_id] = scene, brief
    save()
    return {"scene": scene, "brief": brief, "robot_card": _robot_card(scene)}


@router.get("/scene/{scene_id}")
async def read_scene(scene_id: str):
    scene = get_scene(scene_id)
    return {"scene": scene, "brief": briefs.get(scene_id), "robot_card": _robot_card(scene)}


@router.post("/scene/{scene_id}/layout")
async def save_layout(scene_id: str, body: dict):
    """Keep where the customer put the items and the carton. The moved layout is a new revision with its own tests."""
    old = get_scene(scene_id)
    try:
        scene = apply_layout(old, body.get("poses") or {})
    except (KeyError, TypeError, ValueError) as e:
        raise HTTPException(422, f"bad layout: {e}") from e
    scene["revision"] = old["revision"] + 1
    scenes[scene_id] = scene
    save()
    return {"scene": scene, "brief": briefs.get(scene_id), "robot_card": _robot_card(scene)}


@router.post("/scene/{scene_id}/robot")
async def set_robot(scene_id: str, body: dict):
    """Swap the arm. Like a moved layout, the new arm is a new revision with its own tests (reports go by MJCF hash)."""
    old, robot_id = get_scene(scene_id), body.get("robot_id")
    if not isinstance(robot_id, str) or robot_id not in supported_robots():
        raise HTTPException(422, "This robot is not available in the simulation yet.")
    if (old["robot"].get("model") or DEFAULT_ROBOT) == robot_id:
        return {"scene": old, "brief": briefs.get(scene_id), "robot_card": _robot_card(old)}
    scene = json.loads(json.dumps(old))
    if robot_id == DEFAULT_ROBOT:
        scene["robot"].pop("model", None)
    else:
        scene["robot"]["model"] = robot_id
    scene["revision"] = old["revision"] + 1
    scenes[scene_id] = scene
    save()
    return {"scene": scene, "brief": briefs.get(scene_id), "robot_card": _robot_card(scene)}


@router.post("/scene/{scene_id}/feedback")
async def add_feedback(scene_id: str, body: dict):
    """Store what the customer says after watching the robot. Nothing reads it yet (there is no training to steer)."""
    scene, text = get_scene(scene_id), str(body.get("text", "")).strip()[:2000]
    if not text:
        raise HTTPException(422, "Write your feedback first.")
    notes = store["feedback"].setdefault(scene_id, [])
    notes.append({"revision": scene["revision"], "text": text, "created_at": now()})
    del notes[:-50]
    save()
    return {"saved": len(notes)}


@router.post("/session")
async def make_session(body: dict):
    """"edit": the arm is parked while the customer arranges the station (free). "live": the controller runs (after the result fee)."""
    scene, mode = get_scene(body.get("scene_id")), "edit" if body.get("mode") == "edit" else "live"
    if mode == "live" and not orders.training_unlocked(scene["scene_id"], "result"):
        raise HTTPException(402, "Train your robot and pay the result fee first to watch it run.")
    try:
<<<<<<< HEAD
        return await sim_client.create_session(f"sess_{uuid.uuid4().hex[:8]}", scene, "edit" if body.get("mode") == "edit" else "live")
    except httpx.HTTPStatusError as e:
        detail = e.response.json().get("detail") if e.response.headers.get("content-type", "").startswith("application/json") else None
        raise HTTPException(502, f"sim server refused the session: {detail or e}") from e
=======
        return await sim_client.create_session(f"sess_{uuid.uuid4().hex[:8]}", scene, mode)
>>>>>>> c1c92949adb08cd4727682f9d220ca9afbb0e3c6
    except httpx.HTTPError as e:
        raise HTTPException(502, f"sim server unreachable: {e}") from e


async def _validate(scene: dict, sha: str) -> None:
    try:
        report = await sim_client.run_validation(scene, config.VALIDATION_EPISODES, sha[:12])
        reports[sha] = {**report, "mjcf_sha256": sha, "created_at": now()}
    except Exception as e:
        reports[sha] = {"error": f"{type(e).__name__}: {e}", "overall_pass": False, "tests": [], "mjcf_sha256": sha}
    finally:
        _validating.pop(sha, None)
        save()


@router.post("/validate")
async def validate(body: dict):
    """Free for the customer: run the test suite for this exact scene. The pack can only be bought if it passes."""
    scene = get_scene(body.get("scene_id"))
    sha = mjcf_sha256(scene)
    rep = reports.get(sha)
    if rep and (not rep.get("error") or not body.get("retry")):
        return {"status": "done", "report": rep}
    if sha not in _validating:
        _validating[sha] = asyncio.create_task(_validate(json.loads(json.dumps(scene)), sha))
    return {"status": "running", "report": None}
