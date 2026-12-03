"""Scenes, live sim sessions and the free pre-purchase validation run."""

from __future__ import annotations

import copy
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
from kone_api import labware
from kone_sim.scene import bench_only, ACTUATOR, ARM_ASSET, add_labware, apply_layout, brief_to_scene, max_reach, mjcf_sha256, remove_labware

router = APIRouter(prefix="/api")
_validating: dict[str, asyncio.Task] = {}
DEFAULT_ROBOT = "robotstudio_so101"  # the built-in arm; scene["robot"]["model"] is absent when it is selected


PREFERRED_ROBOT = "ufactory_lite6"  # what a new scene starts with; a desktop arm that suits the bench


def supported_robots() -> list[str]:
    """The arms offered to the customer: the Menagerie arms the sim can run right now. The built-in SO-101-class arm
    is no longer offered; it is only the fallback on a machine where no Menagerie model has been fetched."""
    arms = list(getattr(kone_sim.scene, "supported_robots", lambda: [DEFAULT_ROBOT])())
    return [a for a in arms if a != DEFAULT_ROBOT] or arms


def default_robot() -> str:
    arms = supported_robots()
    return PREFERRED_ROBOT if PREFERRED_ROBOT in arms else arms[0]


def get_scene(scene_id: str) -> dict:
    scene = scenes.get(scene_id or "")
    if not scene:
        raise HTTPException(404, "unknown scene")
    return scene


def _robot_card(scene: dict) -> dict:
    """Link lengths and reach describe the built-in arm; for another model they are what the brief would have got."""
    robot = scene["robot"]
    p = robot.get("params") or {k: v["value"] for k, v in ARM_ASSET["params"].items()}
    return {"model": robot.get("model") or DEFAULT_ROBOT, "params": p, "reason": robot.get("params_reason", ""),
            "reach_m": round(max_reach(p), 3), "actuator": {"id": "sts3215_v1", **ACTUATOR},
            "presets": ARM_ASSET["params"]}


@router.get("/robots")
async def list_robots():
    return {"robots": supported_robots(), "default": default_robot()}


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
    # No packing task on the bench: the tote, the carton and the items to pack are left out.
    scene = bench_only(brief_to_scene(brief, scene_id=scene_id, revision=old["revision"] + 1 if old else 1))
    # The bench starts with the apparatus the job needs: labware already on it is kept across a rebuild; otherwise
    # the items in the brief and the pieces the described method implies are stood on the bench at their standard
    # sizes (a web-sourced size can replace one). The arm for the job is decided in the same step.
    kept = [o for o in (old or {}).get("objects", []) if o["asset_id"] == "labware"]
    suggested = (old or {}).get("robot", {}).get("suggested")
    if kept:
        scene["objects"] += copy.deepcopy(kept)
    else:
        names = [i["item_id"].replace("_", " ") for i in brief["items"] if i.get("accepted")]
        plan = await labware.plan_bench(" ".join([str(body.get("prompt") or ""), *names]), supported_robots(), default_robot())
        suggested = suggested or plan["robot"]
        own = [{"name": n, "key": labware.plan_key(n)} for n in names]
        more = [p for p in plan["pieces"] if p["name"].lower() not in {n.lower() for n in names}]
        fresh = [p for p in more if p["key"] not in {o["key"] for o in own}]
        count: dict[str, int] = {}
        for n, piece in enumerate(own + fresh + [p for p in more if p not in fresh]):  # kinds not on the bench yet go first
            try:
                spec = labware.default_spec(piece["key"])
                if n >= len(own) and count.get(spec["id"], 0) >= 2:
                    continue  # two of one kind are enough; the brief's own items are always placed
                scene = add_labware(scene, spec, name=piece["name"])
                count[spec["id"]] = count.get(spec["id"], 0) + 1
            except (ValueError, KeyError):
                continue  # no room left, or a kind without a standard size
    if suggested:
        scene["robot"]["suggested"] = {"id": suggested["id"], "reason": suggested["reason"]}
    if old:
        model = old["robot"].get("model")  # a rebuild keeps the arm the customer chose
    else:
        model = suggested["id"] if suggested and suggested["id"] in supported_robots() else default_robot()
    if model and model != DEFAULT_ROBOT:
        scene["robot"]["model"] = model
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


@router.post("/scene/{scene_id}/labware")
async def add_scene_labware(scene_id: str, body: dict):
    """Stand a piece of labware (a labware_spec/v1) on the bench: at ``pos`` (x, y) if given, else on a free spot. A new revision."""
    old, spec, pos = get_scene(scene_id), body.get("spec"), body.get("pos")
    if not isinstance(spec, dict):
        raise HTTPException(422, "labware spec required")
    name, url = body.get("name"), body.get("source_url")
    try:
        if pos is not None and not (isinstance(pos, list) and len(pos) == 2):
            raise ValueError("labware pos must be two numbers")
        scene = add_labware(old, spec, name=name[:120] if isinstance(name, str) else None,
                            source_url=url[:2000] if isinstance(url, str) else None, pos=pos)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except (KeyError, TypeError, AttributeError) as e:
        raise HTTPException(422, f"bad labware spec: {e}") from e
    scene["revision"] = old["revision"] + 1
    scenes[scene_id] = scene
    save()
    return {"scene": scene, "brief": briefs.get(scene_id), "robot_card": _robot_card(scene)}


@router.post("/scene/{scene_id}/labware/{instance_id}/remove")
async def remove_scene_labware(scene_id: str, instance_id: str):
    """Take a piece of labware off the bench. A new revision."""
    old = get_scene(scene_id)
    try:
        scene = remove_labware(old, instance_id)
    except KeyError as e:
        raise HTTPException(404, "no such labware") from e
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
    """"edit": the arm is parked while the customer arranges the station (free). "live": the controller runs (after the
    result fee): the scene's latest accepted pick-and-place practice run if there is one, else the scripted planner."""
    scene, mode = get_scene(body.get("scene_id")), "edit" if body.get("mode") == "edit" else "live"
    if mode == "live" and not orders.training_unlocked(scene["scene_id"], "result"):
        raise HTTPException(402, "Train your robot and pay the result fee first to watch it run.")
    try:
        policy = sim_client.accepted_policy(scene["scene_id"]) if mode == "live" else None
        return await sim_client.create_session(f"sess_{uuid.uuid4().hex[:8]}", scene, mode, policy)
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
