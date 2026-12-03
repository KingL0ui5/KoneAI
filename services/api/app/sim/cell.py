"""The simulated robot cell: MuJoCo physics, a vacuum grasp, cursor drags, and the re-planning motion planner.

The planner is scripted, not a neural policy. It re-reads every item's pose on each control tick, which is why
it reacts when an item is dragged away mid-pick.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import mujoco
import numpy as np

from app.contracts import Scene
from app.sim.robot import JOINTS, MIN_FACE_M, SHOULDER_Z, TOOL_LEN
from app.sim.scene import PARK, body_states, render_manifest, scene_to_mjcf, set_home

CTRL_DT = 0.02


@dataclass
class PlannerParams:
    """The values practice runs tune. Defaults are a cautious starting point."""

    speed: float = 0.7  # m/s, cup travel speed
    descend_speed: float = 0.25  # m/s, final approach to a surface
    clearance: float = 0.3  # m, gap kept above obstacles while travelling
    settle_s: float = 0.3  # s, pause before letting go

    BOUNDS = {"speed": (0.4, 2.2), "descend_speed": (0.1, 0.9), "clearance": (0.06, 0.4), "settle_s": (0.0, 0.5)}

    def to_dict(self) -> dict[str, float]:
        return {k: round(v, 3) for k, v in asdict(self).items()}


def _wrap(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


class CellSim:
    def __init__(self, scene: Scene, params: PlannerParams | None = None, spares_per_item: int = 0):
        self.xml, self.meta = scene_to_mjcf(scene, spares_per_item)
        self.model = mujoco.MjModel.from_xml_string(self.xml)
        self.data = mujoco.MjData(self.model)
        set_home(self.model, self.data)
        m = self.model
        self.substeps = round(CTRL_DT / m.opt.timestep)
        self.tcp = m.site("tcp").id
        self.cup = m.body(f"{scene.robot.instance_id}/cup").id
        self.qadr = [m.joint(j).qposadr[0] for j in JOINTS]
        self.items = self.meta.items
        self.body = [m.body(i.body).id for i in self.items]
        self.weld = [m.equality(f"grip/{i.body}").id for i in self.items]
        self.free_q = [m.jnt_qposadr[m.body_jntadr[b]] for b in self.body]
        self.free_v = [m.jnt_dofadr[m.body_jntadr[b]] for b in self.body]
        self.half = [np.array([i.size[0], i.size[1], i.size[2]]) / 2 for i in self.items]
        self.held: int | None = None
        self.drags: dict[int, np.ndarray] = {}
        self.t = 0.0
        self.params = params or PlannerParams()
        self.base = np.array(self.meta.base_pos)
        self.planner = Planner(self)

    # --- item geometry -------------------------------------------------------------------------------------

    def parked(self, i: int) -> bool:
        return self.data.xpos[self.body[i]][0] > PARK / 2

    def top(self, i: int) -> tuple[np.ndarray, float, float, tuple[float, float]] | None:
        """Top-face centre, height, yaw and footprint of an item resting on a face, or None if it is tilted
        or its upward face is too small for the cup."""
        pos, rot = self.data.xpos[self.body[i]], self.data.xmat[self.body[i]].reshape(3, 3)
        k = int(np.argmax(np.abs(rot[2])))
        if abs(rot[2, k]) < 0.985 or (self.items[i].shape == "cylinder" and k != 2):
            return None
        a, b = [ax for ax in range(3) if ax != k]
        foot = (2 * self.half[i][a], 2 * self.half[i][b])
        if min(foot) < MIN_FACE_M:
            return None
        h = 2 * self.half[i][k]
        return pos + np.array([0, 0, h / 2]), h, math.atan2(rot[1, a], rot[0, a]), foot

    def shelf_frame(self, p: np.ndarray) -> np.ndarray:
        d = p - np.array(self.meta.shelf_pos)
        c, s = math.cos(self.meta.shelf_yaw), math.sin(self.meta.shelf_yaw)
        return np.array([c * d[0] + s * d[1], -s * d[0] + c * d[1], d[2]])

    def shelved(self, i: int) -> bool:
        if self.meta.shelf_pos is None or i == self.held or i in self.drags:
            return False
        w, d, h = self.meta.shelf_size
        p = self.shelf_frame(self.data.xpos[self.body[i]])
        rot = self.data.xmat[self.body[i]].reshape(3, 3)
        bottom = p[2] - self.half[i][int(np.argmax(np.abs(rot[2])))]
        return abs(p[0]) <= w / 2 and abs(p[1]) <= d / 2 and h - 0.03 <= bottom < h + 1.0

    # --- grasp and cursor interaction ----------------------------------------------------------------------

    def grasp(self, i: int) -> None:
        d, eq = self.data, self.weld[i]
        r1 = d.xmat[self.cup].reshape(3, 3)
        relquat, neg = np.zeros(4), np.zeros(4)
        mujoco.mju_negQuat(neg, d.xquat[self.cup])
        mujoco.mju_mulQuat(relquat, neg, d.xquat[self.body[i]])
        self.model.eq_data[eq, 0:3] = 0
        self.model.eq_data[eq, 3:6] = r1.T @ (d.xpos[self.body[i]] - d.xpos[self.cup])
        self.model.eq_data[eq, 6:10] = relquat
        d.eq_active[eq] = 1
        self.held = i

    def release(self) -> None:
        if self.held is not None:
            self.data.eq_active[self.weld[self.held]] = 0
            self.held = None

    def index(self, body: str) -> int | None:
        return next((i for i, it in enumerate(self.items) if it.body == body), None)

    def drag(self, body: str, target) -> None:
        i = self.index(body)
        if i is None or self.parked(i):
            return
        if self.held == i:
            self.release()
        self.drags[i] = np.array(target, dtype=float)

    def drop(self, body: str) -> None:
        i = self.index(body)
        if i is not None:
            self.drags.pop(i, None)
            self.data.xfrc_applied[self.body[i]] = 0

    def push(self, body: str, impulse) -> None:
        i = self.index(body)
        if i is not None and not self.parked(i):
            v = self.free_v[i]
            self.data.qvel[v : v + 3] += np.array(impulse, dtype=float) / self.items[i].mass

    def spawn(self, asset_id: str | None, pos) -> str | None:
        """Moves a parked spare into the cell. Returns its body name, or None when no spare is left."""
        for i, it in enumerate(self.items):
            if it.spare and self.parked(i) and (asset_id is None or it.asset_id == asset_id):
                q, v = self.free_q[i], self.free_v[i]
                self.data.qpos[q : q + 7] = [pos[0], pos[1], pos[2], 1, 0, 0, 0]
                self.data.qvel[v : v + 6] = 0
                return it.body
        return None

    def _apply_drags(self) -> None:
        for i, target in self.drags.items():
            m, v = self.items[i].mass, self.free_v[i]
            w = 14.0
            f = m * (w * w * (target - self.data.xpos[self.body[i]]) - 2 * w * self.data.qvel[v : v + 3])
            n = np.linalg.norm(f)
            if n > m * 80:
                f *= m * 80 / n
            f[2] += m * 9.81
            self.data.xfrc_applied[self.body[i], :3] = f
            self.data.qvel[v + 3 : v + 6] *= 0.9

    # --- stepping ------------------------------------------------------------------------------------------

    def step(self) -> None:
        """One 50 Hz control tick."""
        self._apply_drags()
        self.planner.tick()
        mujoco.mj_step(self.model, self.data, self.substeps)
        self.t += CTRL_DT

    def state(self) -> dict:
        return {"t": round(self.t, 3), "bodies": body_states(self.model, self.data), "status": self.planner.status()}

    def manifest(self) -> dict:
        return render_manifest(self.model, self.data, self.meta)


class Planner:
    """Pick the highest reachable unshelved item, carry it over everything else, set it in a free shelf slot."""

    def __init__(self, sim: CellSim):
        self.sim = sim
        self.phase = "idle"
        self.target: int | None = None
        self.slot: np.ndarray | None = None
        self.grasp_offset = 0.0
        self.phase_t = 0.0
        self.cooldown: dict[int, float] = {}
        self.q5 = 0.0
        self.shelf_full = False
        self.drops = 0
        mujoco.mj_forward(sim.model, sim.data)
        self.sp = sim.data.site_xpos[sim.tcp].copy()
        self.home = self.sp.copy()

    # --- frames and reach ----------------------------------------------------------------------------------

    def _to_base(self, p: np.ndarray) -> np.ndarray:
        d = p - self.sim.base
        c, s = math.cos(self.sim.meta.base_yaw), math.sin(self.sim.meta.base_yaw)
        return np.array([c * d[0] + s * d[1], -s * d[0] + c * d[1], d[2]])

    def _from_base(self, p: np.ndarray) -> np.ndarray:
        c, s = math.cos(self.sim.meta.base_yaw), math.sin(self.sim.meta.base_yaw)
        return np.array([c * p[0] - s * p[1], s * p[0] + c * p[1], p[2]]) + self.sim.base

    def _reachable(self, p: np.ndarray) -> bool:
        return self.sim.meta.arm.ik(*self._to_base(p)) is not None

    def _z_max(self, r: float) -> float:
        """Highest cup height (world z) the arm can hold at radius r."""
        reach = 0.975 * self.sim.meta.arm.reach
        return self.sim.base[2] + SHOULDER_Z - TOOL_LEN + math.sqrt(max(reach * reach - r * r, 0.0))

    # --- world queries -------------------------------------------------------------------------------------

    def _candidates(self) -> list[tuple[float, float, int]]:
        sim, out = self.sim, []
        for i in range(len(sim.items)):
            if sim.parked(i) or i in sim.drags or sim.shelved(i) or self.cooldown.get(i, 0) > sim.t:
                continue
            top = sim.top(i)
            if top is None or not self._reachable(top[0]):
                continue
            out.append((-round(top[0][2], 2), float(np.linalg.norm(top[0][:2] - sim.base[:2])), i))
        return sorted(out)

    def _z_clear(self) -> float:
        sim = self.sim
        z = sim.meta.shelf_size[2] + (sim.meta.shelf_pos[2] if sim.meta.shelf_pos else 0)
        for i in range(len(sim.items)):
            if i == sim.held or sim.parked(i):
                continue
            p = sim.data.xpos[sim.body[i]]
            if np.linalg.norm(p[:2] - sim.base[:2]) < sim.meta.arm.reach + 0.5:
                z = max(z, p[2] + sim.half[i].max())
        return z + sim.params.clearance

    def _find_slot(self, i: int) -> tuple[np.ndarray, float] | None:
        """First free, reachable spot on the shelf for item i: (world position of its top centre, yaw)."""
        sim = self.sim
        if sim.meta.shelf_pos is None:
            return None
        top = sim.top(i)
        fa, fb = top[3] if top else (2 * sim.half[i][0], 2 * sim.half[i][1])
        h = top[1] if top else 2 * sim.half[i][2]
        w, d, sh = sim.meta.shelf_size
        yaw = sim.meta.shelf_yaw
        if fb > d - 0.04 and fa <= d - 0.04:
            fa, fb, yaw = fb, fa, yaw + math.pi / 2
        to_shelf = np.array([[math.cos(sim.meta.shelf_yaw), math.sin(sim.meta.shelf_yaw), 0], [-math.sin(sim.meta.shelf_yaw), math.cos(sim.meta.shelf_yaw), 0], [0, 0, 1]])
        taken = []
        for j in range(len(sim.items)):
            if j != i and sim.shelved(j):
                p = sim.shelf_frame(sim.data.xpos[sim.body[j]])
                ext = np.abs(to_shelf @ sim.data.xmat[sim.body[j]].reshape(3, 3)) @ sim.half[j]
                taken.append((p[0], p[1], ext[0], ext[1]))
        margin = 0.03
        ys = [0.0] if 2 * fb + margin > d - 0.04 else [d / 4, -d / 4]
        c, s = math.cos(sim.meta.shelf_yaw), math.sin(sim.meta.shelf_yaw)
        x = -w / 2 + fa / 2 + margin
        while x <= w / 2 - fa / 2 - margin + 1e-9:
            for y in ys:
                if all(abs(x - tx) > fa / 2 + ex + margin or abs(y - ty) > fb / 2 + ey + margin for tx, ty, ex, ey in taken):
                    world = np.array(sim.meta.shelf_pos) + np.array([c * x - s * y, s * x + c * y, sh + h])
                    if self._reachable(world):
                        return world, yaw
            x += 0.03
        return None

    # --- motion --------------------------------------------------------------------------------------------

    def _drive(self, goal: np.ndarray, safe_z: float, final_speed: float) -> bool:
        """Moves the setpoint one tick toward `goal`: up to travel height, across, then down. True on arrival."""
        p, dt = self.sim.params, CTRL_DT
        sp, g = self._to_base(self.sp), self._to_base(goal)
        r, th = math.hypot(sp[0], sp[1]), math.atan2(sp[1], sp[0])
        gr, gth = math.hypot(g[0], g[1]), math.atan2(g[1], g[0])
        base_z = self.sim.base[2]
        travel = min(safe_z, self._z_max(max(r, gr)) - 0.03) - base_z
        if math.hypot(g[0] - sp[0], g[1] - sp[1]) > 0.004:
            small = math.hypot(g[0] - sp[0], g[1] - sp[1]) < 0.06
            if sp[2] < travel - 0.02 and not small:
                sp[2] = min(travel, sp[2] + p.speed * dt)
            else:
                if not small:
                    sp[2] += float(np.clip(travel - sp[2], -p.speed * dt, p.speed * dt))
                dth = _wrap(gth - th)
                th += float(np.clip(dth, -p.speed * dt / max(r, 0.5), p.speed * dt / max(r, 0.5)))
                r += float(np.clip(gr - r, -p.speed * dt, p.speed * dt))
                if abs(_wrap(gth - th)) * r < 0.004 and abs(gr - r) < 0.004:
                    r, th = gr, gth
                sp[0], sp[1] = r * math.cos(th), r * math.sin(th)
        else:
            sp[0], sp[1] = g[0], g[1]
            dz = g[2] - sp[2]
            v = p.speed if abs(dz) > 0.12 else final_speed
            sp[2] += float(np.clip(dz, -v * dt, v * dt))
        self.sp = self._from_base(sp)
        return bool(np.linalg.norm(self.sp - goal) < 1e-3)

    def _command(self, cup_yaw_world: float | None) -> None:
        """Sends joint targets for the current setpoint. `cup_yaw_world` None keeps the cup square to the arm."""
        sim = self.sim
        b = self._to_base(self.sp)
        q = sim.meta.arm.ik(*b)
        if q is None:
            return
        if cup_yaw_world is None:
            want = 0.0
        else:
            # A box looks the same turned 180 degrees, so take whichever equivalent angle is nearest.
            want = q[0] - (cup_yaw_world - sim.meta.base_yaw)
            want = self.q5 + (want - self.q5 + math.pi / 2) % math.pi - math.pi / 2
            if sim.held is not None and sim.items[sim.held].shape == "cylinder":
                want = self.q5
            if abs(want) > 6.0:
                want -= math.copysign(math.pi, want)
        self.q5 += float(np.clip(want - self.q5, -3.0 * CTRL_DT, 3.0 * CTRL_DT))
        q[4] = self.q5
        sim.data.ctrl[:5] = q

    def _set(self, phase: str, target: int | None = None) -> None:
        self.phase, self.target, self.phase_t = phase, target, self.sim.t

    # --- the state machine ---------------------------------------------------------------------------------

    def tick(self) -> None:
        sim, p = self.sim, self.sim.params
        tcp = sim.data.site_xpos[sim.tcp]
        if self.phase in ("carry", "place") and sim.held is None:
            self.drops += 1
            self._set("retreat")
        if sim.t - self.phase_t > 20 and self.phase not in ("idle", "full"):
            if self.target is not None:
                self.cooldown[self.target] = sim.t + 4
            sim.release()
            self._set("retreat")

        if self.phase in ("idle", "full"):
            cands = self._candidates()
            self.shelf_full = bool(cands) and self._find_slot(cands[0][2]) is None
            if cands and not self.shelf_full:
                self._set("pick", cands[0][2])
            else:
                self.phase = "full" if self.shelf_full else "idle"
                self._drive(self.home, max(self._z_clear(), self.home[2]), p.speed)
                self._command(None)
                return

        if self.phase == "pick":
            i = self.target
            top = sim.top(i) if i is not None else None
            if i is None or top is None or i in sim.drags or sim.shelved(i) or sim.parked(i) or not self._reachable(top[0]):
                self._set("idle")
                return self.tick()
            goal = top[0] - np.array([0, 0, 0.004])
            self._drive(goal, self._z_clear(), p.descend_speed)
            self._command(None)
            if np.linalg.norm(tcp[:2] - top[0][:2]) < 0.02 and tcp[2] - top[0][2] < 0.008:
                cup_yaw = sim.meta.base_yaw + sim.data.qpos[sim.qadr[0]] - sim.data.qpos[sim.qadr[4]]
                self.grasp_offset = top[2] - cup_yaw
                sim.grasp(i)
                self.slot = None
                self._set("carry", i)
            return

        if self.phase in ("carry", "place"):
            i = sim.held
            found = self._find_slot(i)
            if found is None:
                # The shelf filled up while carrying: hover until a slot opens.
                self.shelf_full = True
                self._command(None)
                return
            self.shelf_full = False
            if self.slot is None or np.linalg.norm(found[0][:2] - self.slot[0][:2]) > 0.02 and self.phase == "carry":
                self.slot = found
            goal, yaw = self.slot
            height = goal[2] - (sim.meta.shelf_pos[2] + sim.meta.shelf_size[2])
            arrived = self._drive(goal + np.array([0, 0, 0.003]), self._z_clear() + height, p.descend_speed)
            self._command(yaw - self.grasp_offset)
            if arrived and self.phase == "carry":
                self._set("place", i)
            if self.phase == "place" and (sim.t - self.phase_t >= p.settle_s):
                sim.release()
                self._set("retreat")
            return

        if self.phase == "retreat":
            up = np.array([self.sp[0], self.sp[1], min(self._z_clear(), self._z_max(float(np.linalg.norm(self._to_base(self.sp)[:2]))) - 0.03)])
            if self._drive(up, up[2], p.speed) or self.sp[2] >= up[2] - 0.01:
                self._set("idle")
            self._command(None)

    def status(self) -> dict:
        sim = self.sim
        active = [i for i in range(len(sim.items)) if not sim.parked(i)]
        return {
            "phase": self.phase,
            "target": sim.items[self.target].body if self.target is not None and self.phase != "idle" else None,
            "held": sim.items[sim.held].body if sim.held is not None else None,
            "items_shelved": int(sum(sim.shelved(i) for i in active)),
            "items_total": len(active),
            "shelf_full": self.shelf_full,
            "dragging": [sim.items[i].body for i in sim.drags],
        }
