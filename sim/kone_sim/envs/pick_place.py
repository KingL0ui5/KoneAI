"""Pick-and-place on the customer's own station: the same MuJoCo scene the Environment page builds.

The env wraps ``StationSim(scene, controller=False)`` (one compile + settle per env), so training sees exactly the
model the live sim and the test report run. One episode = pick ONE item (``choose_target``) and put it in the place
zone (``scene.task.params.place_zone``; its body is the zone's ``attached_to`` object, the shipping carton today).

The module-level functions are the contract shared with the live sim (``StationSim.policy_control``):

    choose_target(sim) -> item name | None      next item to pick (same rule as the scripted planner)
    observe(sim, target) -> float32[OBS_DIM]     arm-agnostic observation (no joint angles)
    apply_action(sim, action, target)            4-D action in [-1, 1]: tool setpoint dx, dy, dz and gripper

The caller then calls ``sim.step()``. Grasping is the live sim's "grasp assist" (a weld), switched on when the
gripper closes with the tool point on the item, with the scripted planner's tolerance.

Observation (OBS_DIM = 34, world-frame vectors, metres / m/s):
     0- 2  tool point - arm base             17-18  item yaw sin, cos
     3- 5  tool point velocity               19-21  item velocity
     6- 8  tool setpoint - tool point        22-24  place point - tool point
        9  gripper command (+1 closed, -1 open)  25-27  place point - item bottom
       10  target held (1 / 0)               28-30  zone size x, y, wall height
    11-13  item top - tool point                31  item bottom height above the table
    14-16  item size x, y, z                    32  item inside the zone (1 / 0)
                                                33  zone fill height (top of packed items above the zone floor)
The place point is the zone centre at the height an item's bottom should be put down (zone floor or packed items).
"""

from __future__ import annotations

import copy
import math
from typing import Any

import gymnasium as gym
import mujoco
import numpy as np
from gymnasium import spaces

from kone_sim.scene import LAYOUT_HI, LAYOUT_LO, TABLE_Z, brief_to_scene
from kone_sim.station import CLOSED, CONTROL_HZ, OPEN, StationSim, _yaw

OBS_VERSION = "pick_place_obs/v1"
OBS_DIM = 34
ACT_DIM = 4
MAX_SPEED = 0.5  # m/s of the tool setpoint at action 1 (1 cm per 50 Hz step)
SP_LEASH = 0.05  # the setpoint never runs further than this ahead of the tool point
Z_MIN = TABLE_Z + 0.005
Z_MAX = TABLE_Z + 0.40
GRASP_XY, GRASP_Z = 0.025, 0.03  # grasp assist tolerance, as in StationSim.control
FLOOR_T = 0.008  # container floor thickness (scene._box_container)
REST_SPEED = 0.05  # m/s: an item slower than this is at rest

__all__ = ["CONTROL_HZ", "OBS_VERSION", "OBS_DIM", "ACT_DIM", "MAX_SPEED", "PickPlaceEnv", "choose_target",
           "observe", "apply_action", "zone_info", "DEMO_BRIEF"]

# Used when the env is made without a scene (gym.make("KonePickPlace-v0")).
DEMO_BRIEF = {
    "schema": "warehouse_brief/v1", "floor_area_m2": 40, "aisles": 2, "shelf_rows_per_aisle": 2, "source": "demo",
    "task": {"template_id": "pick_place_v1", "from": "tote", "to": "shipping_carton"}, "assumptions": [],
    "items": [
        {"item_id": "well_plate", "shape": "box", "size_m": [0.128, 0.085, 0.014], "mass_kg": 0.046, "mass_estimated": True},
        {"item_id": "tube_rack", "shape": "box", "size_m": [0.10, 0.06, 0.05], "mass_kg": 0.12, "mass_estimated": True},
    ],
}


# ---------------------------------------------------------------------------------------------- shared contract
def zone_info(sim: StationSim) -> dict:
    """The place zone: its body id and size (x, y, wall). Resolved from ``task.params.place_zone`` -> zone ->
    ``attached_to``; falls back to the station's carton. Cached on the sim per manifest revision (a spawn rebuilds)."""
    cache = sim.__dict__.get("_pick_place_zone")
    if cache and cache["rev"] == sim.manifest_revision:
        return cache
    scene = sim.scene
    name = scene.get("task", {}).get("params", {}).get("place_zone")
    zone = next((z for z in scene.get("zones", []) if z.get("zone_id") == name), None)
    body, size = -1, None
    if zone is not None:
        if zone.get("attached_to"):
            body = mujoco.mj_name2id(sim.model, mujoco.mjtObj.mjOBJ_BODY, zone["attached_to"])
        if zone.get("size") and len(zone["size"]) >= 3:
            size = [float(x) for x in zone["size"][:3]]
    if body < 0:
        body = sim.carton["body"]
    if size is None:
        size = [*map(float, sim.carton["size"]), float(sim.carton["wall"])]
    info = {"rev": sim.manifest_revision, "body": int(body), "size": np.array(size)}
    sim.__dict__["_pick_place_zone"] = info
    return info


def _in_zone(sim: StationSim, n: str, z: dict) -> bool:
    """Same test as ``StationSim.is_packed`` (item centre inside the zone footprint, not held), for any zone body."""
    if sim.held == n:
        return False
    d = sim.item_pos(n) - sim.data.xpos[z["body"]]
    sx, sy, wall = z["size"]
    return abs(d[0]) < sx / 2 and abs(d[1]) < sy / 2 and -0.01 < d[2] < wall + 0.12


def _fill_top(sim: StationSim, target: str, z: dict) -> float:
    """World height where the next item's bottom goes: the zone floor, or the top of what is already packed there."""
    top = float(sim.data.xpos[z["body"]][2]) + FLOOR_T
    for n in sim.items:
        if n != target and _in_zone(sim, n, z):
            top = max(top, float(sim.item_pos(n)[2]) + sim.items[n]["h"] / 2)
    return top


def choose_target(sim: StationSim) -> str | None:
    """Next item to pick: not packed, reachable, on or above the table, at rest; the top of the pile first."""
    return sim._pick_target()


def _tcp_vel(sim: StationSim) -> np.ndarray:
    v = np.zeros(6)
    if sim.menagerie:
        if sim.ee_site is not None:
            mujoco.mj_objectVelocity(sim.model, sim.data, mujoco.mjtObj.mjOBJ_SITE, sim.ee_site, v, 0)
        else:
            mujoco.mj_objectVelocity(sim.model, sim.data, mujoco.mjtObj.mjOBJ_BODY, sim.grip_body, v, 0)
    else:
        mujoco.mj_objectVelocity(sim.model, sim.data, mujoco.mjtObj.mjOBJ_SITE, sim.site, v, 0)
    return v[3:]


def observe(sim: StationSim, target: str) -> np.ndarray:
    """The policy's observation of the sim for one target item (see the module docstring). Stateless."""
    d, it, z = sim.data, sim.items[target], zone_info(sim)
    tcp = sim.tcp()
    ip = d.xpos[it["body"]]
    h = it["h"]
    top = ip + np.array([0.0, 0.0, h / 2])
    bottom = ip - np.array([0.0, 0.0, h / 2])
    zp = d.xpos[z["body"]]
    fill = _fill_top(sim, target, z)
    place = np.array([zp[0], zp[1], fill])
    yaw = _yaw(d.xquat[it["body"]])
    obs = np.concatenate([
        tcp - sim.base,
        _tcp_vel(sim),
        sim.sp - tcp,
        [1.0 if sim.grip == CLOSED else -1.0, 1.0 if sim.held == target else 0.0],
        top - tcp,
        np.asarray(it["size"], dtype=float),
        [math.sin(yaw), math.cos(yaw)],
        d.qvel[it["vadr"]:it["vadr"] + 3],
        place - tcp,
        place - bottom,
        z["size"],
        [bottom[2] - TABLE_Z, 1.0 if _in_zone(sim, target, z) else 0.0, fill - (zp[2] + FLOOR_T)],
    ])
    return obs.astype(np.float32)


def apply_action(sim: StationSim, action: np.ndarray, target: str) -> None:
    """Move the tool setpoint by ``action[:3] * MAX_SPEED / CONTROL_HZ`` (kept near the tool, above the table, on the
    table area and reachable), close (``action[3] > 0``) or open the gripper with grasp assist, and write the actuator
    targets. Closing with the tool point on the target attaches it; opening lets go."""
    a = np.clip(np.nan_to_num(np.asarray(action, dtype=float).reshape(-1)[:ACT_DIM]), -1.0, 1.0)
    tcp = sim.tcp()
    sp = sim.sp + a[:3] * (MAX_SPEED / CONTROL_HZ)
    lead = sp - tcp
    n = float(np.linalg.norm(lead))
    if n > SP_LEASH:
        sp = tcp + lead * (SP_LEASH / n)
    sp[0] = min(max(sp[0], LAYOUT_LO[0]), LAYOUT_HI[0])
    sp[1] = min(max(sp[1], LAYOUT_LO[1]), LAYOUT_HI[1])
    sp[2] = min(max(sp[2], Z_MIN), Z_MAX)
    sim.sp = sim._reach_clip(sp)

    close = a[3] > 0
    if close:
        if sim.grip != CLOSED and sim.held is None and target in sim.items:  # the moment the gripper closes
            ip = sim.item_pos(target)
            top = ip[2] + sim.items[target]["h"] / 2
            if np.linalg.norm(tcp[:2] - ip[:2]) < GRASP_XY and abs(tcp[2] - top) < GRASP_Z:
                sim._attach(target)
        sim.grip = CLOSED
    else:
        if sim.held is not None:
            sim._detach()
        sim.grip = OPEN
    sim.data.ctrl[:] = sim.ik(sim.sp, 0.0, sim.grip)


# ---------------------------------------------------------------------------------------------- the env
class PickPlaceEnv(gym.Env):
    """Pick one item and place it in the zone, on the customer's scene. See the module docstring."""

    metadata = {"render_modes": ["rgb_array"], "render_fps": CONTROL_HZ}

    def __init__(
        self,
        scene: dict | None = None,
        scene_file: str | None = None,
        max_steps: int = 300,
        randomize: bool = True,
        render_mode: str | None = None,
        width: int = 480,
        height: int = 360,
        settle_s: float = 0.6,
        prepack_prob: float = 0.3,
        start_jitter: float = 0.06,
        mass_jitter: float = 0.15,
        carton_shift_prob: float = 0.5,
        success_bonus: float = 10.0,
        fail_penalty: float = 5.0,
        action_cost: float = 0.005,
    ) -> None:
        if scene is None and scene_file:
            import json
            from pathlib import Path

            scene = json.loads(Path(scene_file).read_text())
        if scene is None:
            scene = brief_to_scene(DEMO_BRIEF, scene_id="pick_place_demo")
        if render_mode is not None and render_mode not in self.metadata["render_modes"]:
            raise ValueError(f"Unsupported render_mode {render_mode!r}")
        self.scene = copy.deepcopy(scene)
        self.max_steps = int(max_steps)
        self.randomize = bool(randomize)
        self.settle_s = float(settle_s)
        self.prepack_prob = float(prepack_prob)
        self.start_jitter = float(start_jitter)
        self.mass_jitter = float(mass_jitter)
        self.carton_shift_prob = float(carton_shift_prob)
        self.success_bonus, self.fail_penalty, self.action_cost = float(success_bonus), float(fail_penalty), float(action_cost)
        self.render_mode, self.width, self.height = render_mode, int(width), int(height)

        self.sim = StationSim(self.scene, session_id="train", controller=False)
        sim, m = self.sim, self.sim.model
        if not sim.items:
            raise ValueError("the scene has no items to pick")
        self._substeps = int(round(1 / (CONTROL_HZ * m.opt.timestep)))
        self._state_spec = mujoco.mjtState.mjSTATE_INTEGRATION
        self._state0 = np.empty(mujoco.mj_stateSize(m, self._state_spec))
        mujoco.mj_getState(m, sim.data, self._state0, self._state_spec)
        self._ctrl0 = sim.data.ctrl.copy()
        self._sp0 = sim.sp.copy()
        self._qcmd0 = sim.qcmd.copy() if sim.menagerie else None
        self._mass0 = m.body_mass.copy()
        self._inertia0 = m.body_inertia.copy()
        # Where the scene puts each loose object (before settling): randomisation starts from here.
        self._pose0 = {o["instance_id"]: (np.array(o["pose"]["pos"], float), np.array(o["pose"]["quat"], float))
                       for o in self.scene["objects"] if o["instance_id"] in sim.free}
        self.zone = zone_info(sim)
        self.target: str | None = None
        self._phi = 0.0
        self._steps = 0
        self._renderer: mujoco.Renderer | None = None
        self._cam: mujoco.MjvCamera | None = None

        self.action_space = spaces.Box(-1.0, 1.0, shape=(ACT_DIM,), dtype=np.float32)
        self.observation_space = spaces.Box(-np.inf, np.inf, shape=(OBS_DIM,), dtype=np.float32)

    # ------------------------------------------------------------------ reset
    def _place_objects(self, rng: np.random.Generator) -> None:
        sim, d = self.sim, self.sim.data
        names = list(sim.items)
        prepacked: list[str] = []
        if self.randomize and len(names) > 1 and rng.random() < self.prepack_prob:
            k = int(rng.integers(1, len(names)))
            prepacked = [names[i] for i in rng.permutation(len(names))[:k]]
        cpos, cquat = self._pose0[sim.carton["name"]]
        cpos = cpos.copy()
        if self.randomize and rng.random() < self.carton_shift_prob:
            cpos[:2] += rng.uniform([-0.03, -0.03], [0.04, 0.02])
        c = sim.carton
        d.qpos[c["qadr"]:c["qadr"] + 3] = cpos
        d.qpos[c["qadr"] + 3:c["qadr"] + 7] = cquat
        stack = cpos[2] + FLOOR_T + 0.003
        for n in names:
            it = sim.items[n]
            pos, quat = self._pose0[n]
            pos = pos.copy()
            if self.randomize:
                pos[0] += rng.uniform(-0.03, 0.03)
                pos[1] += rng.uniform(-0.025, 0.025)
                yaw = rng.uniform(-0.6, 0.6)
                quat = np.array([math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)])
            if n in prepacked:  # already put away: stacked in the zone
                pos = np.array([cpos[0] + rng.uniform(-0.02, 0.02), cpos[1] + rng.uniform(-0.02, 0.02), stack + it["h"] / 2])
                stack += it["h"] + 0.005
            d.qpos[it["qadr"]:it["qadr"] + 3] = pos
            d.qpos[it["qadr"] + 3:it["qadr"] + 7] = quat
        if self.randomize and self.mass_jitter > 0:
            m = sim.model
            for n in names:
                b = sim.items[n]["body"]
                k = rng.uniform(1 - self.mass_jitter, 1 + self.mass_jitter)
                m.body_mass[b] = self._mass0[b] * k
                m.body_inertia[b] = self._inertia0[b] * k

    def _settle(self, seconds: float) -> None:
        sim, m = self.sim, self.sim.model
        for _ in range(max(int(seconds * CONTROL_HZ), 1)):
            sim.data.ctrl[:] = sim.ik(sim.sp, 0.0, sim.grip)
            mujoco.mj_step(m, sim.data, nstep=self._substeps)

    def reset(self, *, seed: int | None = None, options: dict[str, Any] | None = None):
        super().reset(seed=seed)
        sim, m, rng = self.sim, self.sim.model, self.np_random
        self.target = None
        for attempt in range(8):
            mujoco.mj_setState(m, sim.data, self._state0, self._state_spec)
            sim.data.eq_active[:] = 0
            sim.data.ctrl[:] = self._ctrl0
            sim.data.xfrc_applied[:] = 0
            m.body_mass[:] = self._mass0
            m.body_inertia[:] = self._inertia0
            if sim.menagerie:
                sim.qcmd = self._qcmd0.copy()
            sim.held, sim.grip, sim.target, sim.skip, sim.pushes = None, OPEN, None, {}, []
            sim.sp = self._sp0.copy()
            if attempt < 7:
                self._place_objects(rng)
            if self.randomize and self.start_jitter > 0:  # the arm drives there while the items settle
                goal = self._sp0 + rng.uniform(-1, 1, 3) * np.array([self.start_jitter, self.start_jitter, self.start_jitter / 2])
                sim.sp = sim._reach_clip(np.clip(goal, [LAYOUT_LO[0], LAYOUT_LO[1], Z_MIN + 0.08], [LAYOUT_HI[0], LAYOUT_HI[1], Z_MAX]))
            mujoco.mj_forward(m, sim.data)
            self._settle(self.settle_s)
            for _ in range(3):  # give a slow pile a little longer to come to rest
                self.target = choose_target(sim)
                if self.target is not None:
                    break
                self._settle(0.2)
            if self.target is not None:
                break
        if self.target is None:
            raise RuntimeError("no reachable item at rest to pick in this scene")
        sim.data.time = 0.0
        mujoco.mj_forward(m, sim.data)
        self._steps = 0
        self._phi, _ = self._potential()
        return observe(sim, self.target), self._info(False, 0.0)

    # ------------------------------------------------------------------ reward
    def _potential(self) -> tuple[float, float]:
        """Staged progress (reach 0..1, carrying 2..5, released in the zone 6) and the current stage's distance."""
        sim, z, n = self.sim, self.zone, self.target
        ip = sim.item_pos(n)
        h = sim.items[n]["h"]
        tcp = sim.tcp()
        if sim.held != n:
            if _in_zone(sim, n, z):
                return 6.0, 0.0
            dist = float(np.linalg.norm(tcp - (ip + [0, 0, h / 2])))
            return 1.0 - math.tanh(10 * dist), dist
        zp = sim.data.xpos[z["body"]]
        sx, sy, wall = z["size"]
        bottom = ip[2] - h / 2
        dxy = float(np.linalg.norm(ip[:2] - zp[:2]))
        inside = abs(ip[0] - zp[0]) < sx / 2 - 0.01 and abs(ip[1] - zp[1]) < sy / 2 - 0.01
        fill = _fill_top(sim, n, z)
        clear_z = max(zp[2] + wall, fill) + 0.01
        clearance = 1.0 if inside else min(max((bottom - clear_z) / 0.03, 0.0), 1.0)
        above = max(bottom - fill, 0.0)
        phi = 2.0 + 1.5 * (1 - math.tanh(5 * dxy)) + 0.5 * clearance + (1 - math.tanh(10 * above)) * float(inside)
        return phi, float(math.hypot(dxy, above))

    def _info(self, success: bool, dist: float) -> dict:
        sim, n = self.sim, self.target
        return {"is_success": bool(success), "packed": bool(_in_zone(sim, n, self.zone)), "held": sim.held == n,
                "distance": float(dist), "target": n, "items_packed": len(sim.packed())}

    # ------------------------------------------------------------------ step
    def step(self, action):
        sim, n = self.sim, self.target
        a = np.clip(np.asarray(action, dtype=np.float64).reshape(-1), -1.0, 1.0)
        apply_action(sim, a, n)
        sim.step()
        self._steps += 1
        phi, dist = self._potential()
        reward = phi - self._phi - self.action_cost * float(np.sum(np.square(a[:3])))
        self._phi = phi
        ip = sim.item_pos(n)
        success = (sim.held is None and _in_zone(sim, n, self.zone)
                   and float(np.linalg.norm(sim.data.qvel[sim.items[n]["vadr"]:sim.items[n]["vadr"] + 3])) < REST_SPEED)
        failed = ip[2] < TABLE_Z - 0.05 or sim.data.xpos[self.zone["body"]][2] < TABLE_Z - 0.05
        if success:
            reward += self.success_bonus
        elif failed:
            reward -= self.fail_penalty
        terminated = bool(success or failed)
        truncated = bool(not terminated and self._steps >= self.max_steps)
        return observe(sim, n), float(reward), terminated, truncated, self._info(success, dist)

    # ------------------------------------------------------------------ render
    def render(self):
        if self.render_mode != "rgb_array":
            return None
        if self._renderer is None:
            self._renderer = mujoco.Renderer(self.sim.model, height=self.height, width=self.width)
            cam = mujoco.MjvCamera()
            cam.type = mujoco.mjtCamera.mjCAMERA_FREE
            base = self.sim.base
            cam.lookat[:] = [base[0] + 0.12, base[1], TABLE_Z + 0.06]
            cam.distance, cam.azimuth, cam.elevation = 0.9, 155.0, -32.0
            self._cam = cam
        self._renderer.update_scene(self.sim.data, camera=self._cam)
        return self._renderer.render()

    def close(self) -> None:
        if self._renderer is not None:
            self._renderer.close()
            self._renderer = None
