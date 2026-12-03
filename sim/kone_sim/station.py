"""Live packing-station simulation: MuJoCo physics + the scripted pick-and-place controller ("motion planner"), or a
trained pick-and-place policy (``kone_sim.policy``) when the customer has accepted a practice run.

The controller re-plans from every item's current pose at each 50 Hz control step, so it reacts to drags, pushes
and spawned items. Grasping uses a weld constraint that switches on when the closed gripper is on the item
("grasp assist"): the arm carries the real payload, but finger-object friction is NOT simulated.
"""

from __future__ import annotations

import copy
import math

import mujoco
import numpy as np

from kone_sim.policy import Policy
from kone_sim.scene import (ARMS, DEFAULT_ROBOT, JOINT_RANGE, LAYOUT_HI, LAYOUT_LO, TABLE_Z, arm_base, arm_feasible, arm_ik, arm_info,
                            check_item, item_object, robot_model, scene_model)

CONTROL_HZ = 50
# Learned pipetting protocol (KoneProtocol-v0 policies): the same rules as kone_sim.warp_env.protocol.
PROTO_HOVER, PROTO_TOL_WELL, PROTO_TOL_TUBE, PROTO_TOL_Z, PROTO_HOLD, PROTO_STUCK_S = 0.025, 0.0022, 0.0045, 0.004, 3, 6.0
PROTO_MAX_SPEED, PROTO_LEASH = 0.5, 0.05
PROTO_KI = float(__import__("os").environ.get("KONE_PROTO_KI", "0.3"))
# KONE_PROTO_SCRIPTED=1: the protocol is driven by a scripted controller (setpoint straight to the target) instead of
# the trained policy; the same targets, tolerances, tracking loop and status, labelled as scripted.
PROTO_SCRIPTED = __import__("os").environ.get("KONE_PROTO_SCRIPTED", "") == "1"  # tracking integrator gain per control step
# The policy practised on the SO-101 bench: its "tool relative to base" input is given as seen from a virtual base
# at this offset from the current target (where the SO-101 base sits relative to its deck), so any arm and layout
# look like the practice bench. Every other input is relative to the tool, target or setpoint.
PROTO_OBS_BASE_OFFSET = np.array([0.20, 0.0, 0.065])
SCRIPTED, LEARNED = "scripted_motion_planner_v1", "learned_policy_v1"
NO_POLICY = "no practice run accepted yet"
POLICY_TARGET_S = 20.0  # a policy gets this long per item before it is set aside for a while
OPEN, CLOSED = 0.9, 0.0  # gripper joint targets
JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper")
_CLIP_SCALES = sorted(np.linspace(0.3, 2.0, 69), key=lambda k: abs(k - 1.0))
_Q_LO = np.array([lo for lo, _ in JOINT_RANGE.values()]) + 0.03
_Q_HI = np.array([hi for _, hi in JOINT_RANGE.values()]) - 0.03
_GEOM_TYPES = {0: "plane", 2: "sphere", 3: "capsule", 5: "cylinder", 6: "box", 7: "mesh"}


def _yaw(q) -> float:
    w, x, y, z = q
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def _wrap(a: float, period: float = 2 * math.pi) -> float:
    return (a + period / 2) % period - period / 2


class StationSim:
    def __init__(self, scene: dict, session_id: str = "local", seed: int = 0, controller: bool = True,
                 policy: Policy | None = None, policy_note: str | None = None):
        """``controller=False`` is the layout-edit mode: physics and drags work, the arm stays parked.
        ``policy``: a trained pick-and-place policy drives the arm instead of the scripted planner (live mode only).
        ``policy_note``: why there is no policy (shown to the customer), e.g. a run that failed to load."""
        self.scene = copy.deepcopy(scene)
        self.session_id = session_id
        self.controller = controller
        self.policy = policy if controller else None
        self.policy_note = policy_note
        self._pp = None  # kone_sim.envs.pick_place, imported when a policy first acts
        self.rng = np.random.default_rng(seed)
        self.pushes: list[tuple[int, np.ndarray, float]] = []
        self.manifest_revision = 0
        self._build()

    # ------------------------------------------------------------------ model
    def _build(self, keep_robot: dict | None = None) -> None:
        self.model = scene_model(self.scene)
        self.data = mujoco.MjData(self.model)
        m = self.model
        self.rn = self.scene["robot"]["instance_id"]
        self.arm = robot_model(self.scene)
        self.menagerie = self.arm != DEFAULT_ROBOT
        if self.menagerie:
            self._bind_menagerie()
        else:
            p = self.scene["robot"]["params"]
            self.l1, self.l2 = p["upper_arm_length"], p["forearm_length"]
            self.base = np.array(self.scene["robot"]["base_pose"]["pos"], dtype=float)
            self.site = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, f"{self.rn}/gripperframe")
            self.grip_body = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, f"{self.rn}/gripper")
            self.jadr = [m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"{self.rn}/{j}")] for j in JOINTS]
        self.items: dict[str, dict] = {}
        self.carton = None  # a bench without the packing task has no carton, tote or items
        self.labware: dict[str, dict] = {}  # loose like the carton: dragged and pushed, never packed
        for o in self.scene["objects"]:
            n = o["instance_id"]
            bid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, n)
            if o["asset_id"].startswith("item_"):
                jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"{n}/free")
                self.items[n] = {"body": bid, "qadr": m.jnt_qposadr[jid], "vadr": m.jnt_dofadr[jid],
                                 "eq": mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_EQUALITY, f"grasp/{n}"),
                                 "h": o["params"]["size"][2], "size": o["params"]["size"]}
            elif o["asset_id"].startswith("shipping_carton"):
                jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"{n}/free")
                self.carton = {"name": n, "body": bid, "qadr": m.jnt_qposadr[jid], "vadr": m.jnt_dofadr[jid],
                               "size": o["params"]["size"], "wall": o["params"]["wall"], "upright": True}
            elif o["asset_id"] == "labware":
                jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"{n}/free")
                self.labware[n] = {"body": bid, "qadr": m.jnt_qposadr[jid], "vadr": m.jnt_dofadr[jid],
                                   "h": o["params"]["spec"]["size_m"][2], "upright": True}
        self.free = {**self.items, **({self.carton["name"]: self.carton} if self.carton else {}), **self.labware}
        if keep_robot:
            for a, v in zip(self.jadr, keep_robot["q"]):
                self.data.qpos[a] = v
            self.data.ctrl[:] = keep_robot["ctrl"]
            if self.menagerie:
                self.qcmd = self.data.qpos[self.aq].copy()
        elif self.menagerie:  # parked in the arm's own home pose
            self.data.ctrl[:] = self.ctrl_rest
            self.data.ctrl[self.act] = self.qcmd
        else:
            self.data.ctrl[:] = self.ik(np.array([0.18, 0.0, TABLE_Z + 0.16]), 0.0, OPEN)
            for a, v in zip(self.jadr, self.data.ctrl):
                self.data.qpos[a] = v
        if not keep_robot:  # let the items come to rest in the tote before the robot starts
            mujoco.mj_step(m, self.data, nstep=int(1.2 / m.opt.timestep))
            self.data.time = 0.0
        mujoco.mj_forward(m, self.data)
        self.sp = self.tcp().copy()
        self.phase, self.target, self.held = "approach", None, None
        self.phase_t = self.data.time
        self.roll, self.grip, self.rel_yaw = 0.0, OPEN, 0.0
        self.skip: dict[str, float] = {}
        self.manifest_revision += 1

    def _bind_menagerie(self) -> None:
        """Look up what the controller needs in an attached Menagerie arm: tool frame, arm joints, actuators, home."""
        m, d, cfg, info = self.model, self.data, ARMS[self.arm], arm_info(self.arm)
        self.base = np.array(arm_base(self.scene), dtype=float)
        kind, name = cfg["ee"]
        self.ee_site = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, f"{self.rn}/{name}") if kind == "site" else None
        self.grip_body = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, f"{self.rn}/{info['ee_body']}")
        self.aj, b = [], self.grip_body  # the joints between the base and the tool, base first (fingers are not on this chain)
        while b > 0:
            self.aj[:0] = range(m.body_jntadr[b], m.body_jntadr[b] + m.body_jntnum[b])
            b = m.body_parentid[b]
        self.aq, self.av = [m.jnt_qposadr[j] for j in self.aj], [m.jnt_dofadr[j] for j in self.aj]
        limited = m.jnt_limited[self.aj].astype(bool)
        self.q_lo = np.where(limited, m.jnt_range[self.aj, 0] + 0.03, -2 * math.pi)
        self.q_hi = np.where(limited, m.jnt_range[self.aj, 1] - 0.03, 2 * math.pi)
        by_joint = {int(m.actuator_trnid[a, 0]): a for a in range(m.nu) if m.actuator_trntype[a] == mujoco.mjtTrn.mjTRN_JOINT}
        self.act = [by_joint[j] for j in self.aj]
        self.ctrl_rest = np.array(info["ctrl"], dtype=float)  # the gripper stays as in the home keyframe: grasping is the weld
        prefix = f"{self.rn}/"
        self.jadr = [m.jnt_qposadr[j] for j in range(m.njnt) if (mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_JOINT, j) or "").startswith(prefix)]
        for jn, v in info["home"].items():
            d.qpos[m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, prefix + jn)]] = v
        self.qcmd = d.qpos[self.aq].copy()
        self.ikd = mujoco.MjData(m)
        mujoco.mj_kinematics(m, d)
        _, rot = self._tool(d)
        # Hold the tool straight down, keeping the heading it has at home so the wrist starts near the middle of its range.
        z = rot[:, 2]
        self.tool_sign = 1.0 if z[2] <= 0 else -1.0
        x = np.array([rot[0, 0], rot[1, 0], 0.0])
        x = x / np.linalg.norm(x) if np.linalg.norm(x) > 0.2 else np.array([1.0, 0.0, 0.0])
        zd = np.array([0.0, 0.0, -self.tool_sign])
        self.rot_goal = np.column_stack([x, np.cross(zd, x), zd])

    def _tool(self, d: mujoco.MjData) -> tuple[np.ndarray, np.ndarray]:
        """Tool point and tool frame of a Menagerie arm."""
        if self.ee_site is not None:
            pos, rot = d.site_xpos[self.ee_site], d.site_xmat[self.ee_site].reshape(3, 3)
        else:
            pos, rot = d.xpos[self.grip_body], d.xmat[self.grip_body].reshape(3, 3)
        return pos + rot[:, 2] * ARMS[self.arm]["tool"], rot

    def manifest(self, meshes: bool = True) -> dict:
        """``meshes=False`` leaves the mesh data out, for a client that already holds this robot's meshes."""
        m = self.model
        bodies: dict[str, list] = {}
        with_meshes, meshes = meshes, {}
        for g in range(m.ngeom):
            t = _GEOM_TYPES.get(int(m.geom_type[g]))
            if t is None or t == "plane":
                continue
            name = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, m.geom_bodyid[g]) or "world"
            if self.menagerie and name.startswith(f"{self.rn}/") and m.geom_group[g] == 3:
                continue  # Menagerie keeps collision shapes in group 3; only the visual ones are drawn
            if name in self.labware and m.geom_group[g] == 3:
                continue  # so does labware
            rgba = m.mat_rgba[m.geom_matid[g]] if m.geom_matid[g] >= 0 else m.geom_rgba[g]
            geom = {"type": t, "size": [round(float(x), 5) for x in m.geom_size[g]],
                    "pos": [round(float(x), 5) for x in m.geom_pos[g]],
                    "quat": [round(float(x), 5) for x in m.geom_quat[g]],
                    "rgba": [round(float(x), 3) for x in rgba]}
            if t == "mesh":
                mid = int(m.geom_dataid[g])
                geom["mesh"] = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_MESH, mid)
                if with_meshes and geom["mesh"] not in meshes:
                    v0, f0 = m.mesh_vertadr[mid], m.mesh_faceadr[mid]
                    meshes[geom["mesh"]] = {"vertices": np.round(m.mesh_vert[v0:v0 + m.mesh_vertnum[mid]], 4).ravel().tolist(),
                                            "faces": m.mesh_face[f0:f0 + m.mesh_facenum[mid]].ravel().tolist()}
            bodies.setdefault(name, []).append(geom)
        return {"schema": "sim_manifest/v1", "session_id": self.session_id, "revision": self.manifest_revision,
                "bodies": bodies, "meshes": meshes, "robot": self.arm, "draggable": list(self.free), "control_hz": CONTROL_HZ,
                "labware": {o["instance_id"]: {"name": o["params"].get("name") or o["params"]["spec"]["kind"],
                                               "kind": o["params"]["spec"]["kind"], "source_url": o["params"].get("source_url")}
                            for o in self.scene["objects"] if o["asset_id"] == "labware"},
                "mode": "live" if self.controller else "edit", **self.brain(), "grasp_assist": True,
                "spawnable": [i["item_id"] for i in self.scene.get("items", []) if i.get("accepted")] if self.controller else []}

    def brain(self) -> dict:
        """What drives the arm: ``controller`` (None in edit mode), the practice run behind it, and why not, if not."""
        if not self.controller:
            return {"controller": None, "policy_run_id": None, "policy_note": None}
        if self.policy is not None and PROTO_SCRIPTED and getattr(self.policy, "protocol", False):
            return {"controller": SCRIPTED, "policy_run_id": None, "policy_note": "scripted pipetting controller"}
        if self.policy is not None:
            return {"controller": LEARNED, "policy_run_id": self.policy.run_id, "policy_note": None}
        return {"controller": SCRIPTED, "policy_run_id": None, "policy_note": self.policy_note or NO_POLICY}

    # ------------------------------------------------------------------ kinematics
    def ik(self, tcp_world: np.ndarray, roll: float, grip: float) -> np.ndarray:
        """Joint targets for a tool point in the world frame, tool pointing straight down."""
        if self.menagerie:
            return self._ik_menagerie(tcp_world)
        q = np.array([*arm_ik(self.l1, self.l2, *(tcp_world - self.base)), roll, grip])
        return np.clip(q, _Q_LO, _Q_HI)  # never command a joint against its end stop

    def _ik_menagerie(self, tcp_world: np.ndarray) -> np.ndarray:
        """Numerical IK (damped least squares) for any arm: tool point on the target, tool frame on ``rot_goal``.
        Warm-started from the last command, so each control step is a small correction."""
        m, d = self.model, self.ikd
        d.qpos[:] = self.data.qpos
        q = self.qcmd.copy()
        jp, jr = np.zeros((3, m.nv)), np.zeros((3, m.nv))
        for _ in range(6):
            d.qpos[self.aq] = q
            mujoco.mj_kinematics(m, d)
            mujoco.mj_comPos(m, d)
            pos, rot = self._tool(d)
            ep = tcp_world - pos
            n = np.linalg.norm(ep)
            if n > 0.05:
                ep *= 0.05 / n
            er = 0.5 * sum(np.cross(rot[:, k], self.rot_goal[:, k]) for k in range(3))
            mujoco.mj_jac(m, d, jp, jr, pos, self.grip_body)
            jac = np.vstack([jp[:, self.av], jr[:, self.av]])
            err = np.concatenate([ep, 0.5 * er])
            q = np.clip(q + jac.T @ np.linalg.solve(jac @ jac.T + 1e-3 * np.eye(6), err), self.q_lo, self.q_hi)
        self.qcmd = q
        ctrl = self.ctrl_rest.copy()
        ctrl[self.act] = q
        return ctrl

    def tcp(self) -> np.ndarray:
        return self._tool(self.data)[0] if self.menagerie else self.data.site_xpos[self.site]

    def item_pos(self, n: str) -> np.ndarray:
        return self.data.xpos[self.items[n]["body"]]

    def carton_pos(self) -> np.ndarray:
        return self.data.xpos[self.carton["body"]]

    def reachable(self, pos) -> bool:
        """Can the tool get down to an object lying at ``pos``?"""
        x, y, z = np.asarray(pos) - self.base
        if self.menagerie:
            lo, hi = ARMS[self.arm]["reach"]
            return lo < math.hypot(x, y) < hi
        return math.hypot(x, y) > 0.07 and arm_feasible(self.l1, self.l2, x, y, max(z, 0.0) + 0.01)

    def is_packed(self, n: str) -> bool:
        if self.held == n:
            return False
        d = self.item_pos(n) - self.carton_pos()
        sx, sy = self.carton["size"]
        return abs(d[0]) < sx / 2 and abs(d[1]) < sy / 2 and -0.01 < d[2] < self.carton["wall"] + 0.12

    # ------------------------------------------------------------------ grasp assist
    def _attach(self, n: str) -> None:
        it = self.items[n]
        d, eq = self.data, it["eq"]
        gp, gq = d.xpos[self.grip_body], d.xquat[self.grip_body]
        neg = np.zeros(4)
        mujoco.mju_negQuat(neg, gq)
        rel_p, rel_q = np.zeros(3), np.zeros(4)
        mujoco.mju_rotVecQuat(rel_p, d.xpos[it["body"]] - gp, neg)
        mujoco.mju_mulQuat(rel_q, neg, d.xquat[it["body"]])
        self.model.eq_data[eq, 0:3] = 0
        self.model.eq_data[eq, 3:6] = rel_p
        self.model.eq_data[eq, 6:10] = rel_q
        self.model.eq_data[eq, 10] = 1.0
        d.eq_active[eq] = 1
        self.held = n
        self.grasp_z = float(self.tcp()[2])
        if not self.menagerie:  # a Menagerie arm keeps its tool heading fixed, so the item keeps the yaw it was picked with
            pan = d.qpos[self.jadr[0]]
            self.rel_yaw = _yaw(d.xquat[it["body"]]) - (pan - d.qpos[self.jadr[4]])

    def _detach(self) -> None:
        if self.held:
            self.data.eq_active[self.items[self.held]["eq"]] = 0
        self.held = None

    # ------------------------------------------------------------------ controller
    def _set_phase(self, phase: str) -> None:
        self.phase, self.phase_t = phase, self.data.time

    def _pick_target(self) -> str | None:
        now = self.data.time
        cands = [n for n in self.items if not self.is_packed(n) and self.skip.get(n, 0) < now
                 and self.reachable(self.item_pos(n)) and self.item_pos(n)[2] > TABLE_Z - 0.05
                 and np.linalg.norm(self.data.qvel[self.items[n]["vadr"]:self.items[n]["vadr"] + 3]) < 0.08]  # at rest
        if not cands:
            return None
        return max(cands, key=lambda n: self.item_pos(n)[2])  # top of the pile first

    def _reach_clip(self, p: np.ndarray) -> np.ndarray:
        """Nearest point at the same height, moved radially in or out from the base, that the arm can reach with
        the tool pointing down (far goals are out of reach; high goals close to the base exceed the wrist range)."""
        d = p[:2] - self.base[:2]
        if self.menagerie:
            lo, hi = ARMS[self.arm]["reach"]
            r = float(np.linalg.norm(d))
            d = d * float(np.clip(r, lo + 0.01, hi - 0.01)) / r if r > 1e-6 else np.array([lo + 0.01, 0.0])
            return np.array([*(self.base[:2] + d), p[2]])
        for k in _CLIP_SCALES:
            q = np.array([*(self.base[:2] + d * k), p[2]])
            if arm_feasible(self.l1, self.l2, *(q - self.base)):
                return q
        return p

    def _move_sp(self, goal: np.ndarray, speed: float = 0.45) -> float:
        goal = self._reach_clip(goal)
        step = goal - self.sp
        dist = float(np.linalg.norm(step))
        lim = speed / CONTROL_HZ
        self.sp = self._reach_clip(goal.copy() if dist <= lim else self.sp + step * lim / dist)  # stay reachable on the way
        return float(np.linalg.norm(self.tcp() - goal))

    def control(self) -> None:
        t = self.data.time
        elapsed = t - self.phase_t
        transport_z = None
        if self.held:
            clear = max([max(self.carton_pos()[2], TABLE_Z) + self.carton["wall"]]
                        + [self.item_pos(n)[2] + self.items[n]["h"] / 2 + 0.01 for n in self.packed()])
            transport_z = max(clear + self.items[self.held]["h"] + 0.07, self.grasp_z + 0.05)
        if self.phase in ("approach", "descend", "grasp"):
            if self.target is None or self.target not in self.items or self.is_packed(self.target) \
                    or not self.reachable(self.item_pos(self.target)):
                self.target = self._pick_target()
                self._set_phase("approach")
            if self.target is None:
                self.grip = OPEN
                self._move_sp(self.base + np.array([0.18, 0.0, 0.16]))
            else:
                ip = self.item_pos(self.target)
                top = ip[2] + self.items[self.target]["h"] / 2
                self.grip = OPEN if self.phase != "grasp" else CLOSED
                self.roll = 0.0
                if self.phase == "approach":
                    err = self._move_sp(np.array([ip[0], ip[1], top + 0.07]))
                    if err < 0.015:
                        self.descend_xy = ip[:2].copy()
                        self._set_phase("descend")
                elif self.phase == "descend":
                    err = self._move_sp(np.array([ip[0], ip[1], top + 0.004]), speed=0.25)
                    if np.linalg.norm(ip[:2] - self.descend_xy) > 0.03:  # the item was moved under us
                        self._set_phase("approach")
                    elif err < 0.012:
                        self._set_phase("grasp")
                elif elapsed > 0.25:
                    if np.linalg.norm(self.tcp()[:2] - ip[:2]) < 0.025 and abs(self.tcp()[2] - top) < 0.03:
                        self._attach(self.target)
                        self._set_phase("lift")
                    else:
                        self._set_phase("approach")
                if elapsed > 8.0:  # stuck: try something else for a while
                    self.skip[self.target] = t + 4.0
                    self.target = None
                    self._set_phase("approach")
        elif self.held is None and self.phase in ("lift", "transport", "lower"):
            self._set_phase("approach")  # item was taken out of the gripper
        elif self.phase == "lift":
            if self._move_sp(np.array([self.sp[0], self.sp[1], transport_z])) < 0.02 or elapsed > 3.0:
                self._set_phase("transport")
        elif self.phase in ("transport", "lower"):
            cp = self.carton_pos()
            pan = math.atan2(cp[1] - self.base[1], cp[0] - self.base[0])
            want = _yaw(self.data.xquat[self.carton["body"]])
            self.roll = float(np.clip(_wrap(pan - (want - self.rel_yaw), math.pi), -2.7, 2.7))
            if not self.reachable(cp):
                self.phase_t = t
                self._move_sp(np.array([self.sp[0], self.sp[1], transport_z]))  # wait for the carton to come back
            elif self.phase == "transport":
                if self._move_sp(np.array([cp[0], cp[1], transport_z])) < 0.015:
                    self.lower_xy = cp[:2].copy()
                    self._set_phase("lower")
            else:
                goal = np.array([cp[0], cp[1], cp[2] + 0.012 + self.items[self.held]["h"] + 0.012 * len(self.packed())])
                if np.linalg.norm(cp[:2] - self.lower_xy) > 0.03:  # the carton was moved under us
                    self._set_phase("transport")
                elif self._move_sp(goal, speed=0.2) < 0.015 or elapsed > 2.5 or self._held_touching():
                    self._set_phase("release")
            if elapsed > 10.0:
                self._set_phase("release")
        elif self.phase == "release":
            self.grip = OPEN
            self._detach()
            if elapsed > 0.25:
                self._set_phase("retreat")
        elif self.phase == "retreat":
            self.roll = 0.0
            if self._move_sp(np.array([self.sp[0], self.sp[1], TABLE_Z + 0.16])) < 0.03 or elapsed > 1.5:
                self.target = None
                self._set_phase("approach")
        self.data.ctrl[:] = self.ik(self.sp, self.roll, self.grip)

    def _held_touching(self) -> bool:
        b = self.items[self.held]["body"]
        return any(c.dist < 0.001 and b in (self.model.geom_bodyid[c.geom1], self.model.geom_bodyid[c.geom2])
                   for c in self.data.contact[:self.data.ncon])

    def packed(self) -> list[str]:
        return [n for n in self.items if self.is_packed(n)]

    # ------------------------------------------------------------------ learned policy
    def policy_control(self) -> None:
        """One step of the trained policy: keep a target item until it is packed, out of reach or timed out, then
        observe -> act -> ``apply_action`` (which writes ``data.ctrl`` and attaches/detaches the grasp assist).
        Any error falls back to the scripted planner for the rest of the session (and says so in the manifest)."""
        try:
            if self._pp is None:
                from kone_sim.envs import pick_place
                self._pp = pick_place
            t = self.data.time
            tgt = self.target
            if tgt is not None and self.held != tgt and (
                    tgt not in self.items or self.is_packed(tgt) or not self.reachable(self.item_pos(tgt))):
                tgt = None
            if tgt is not None and self.held is None and t - self.phase_t > POLICY_TARGET_S:
                self.skip[tgt] = t + 4.0
                tgt = None
            if tgt is None and self.held is not None:
                tgt = self.held  # never let go of the target while carrying it
            if tgt is None:
                tgt = self._pp.choose_target(self)
                if tgt is not None and self.skip.get(tgt, 0) >= t:  # set aside: prefer another item if there is one
                    tgt = self._pick_target() or tgt
                self.phase_t = t
            self.target = tgt
            if tgt is None:
                self.phase = "idle"
                return  # nothing to do: the actuators keep their last targets
            self._pp.apply_action(self, self.policy.act(self._pp.observe(self, tgt)), tgt)
            phase = "carry" if self.held else "approach"
            if phase != self.phase:
                self.phase_t = t  # picking up or letting go restarts the clock for this item
            self.phase = phase
        except Exception as e:  # noqa: BLE001  (a broken policy must not stop the session)
            self._fallback(f"practice run {self.policy.run_id} stopped working ({type(e).__name__}: {e})")

    # ------------------------------------------------------------------ learned pipetting protocol
    def _protocol_setup(self) -> None:
        """Sources (tube rack slots / tube openings) and destinations (plate wells) from the scene's labware sites."""
        m = self.model
        self._protocol_bring_in_reach()
        src, dst = [], []
        for o in self.scene["objects"]:
            if o["asset_id"] != "labware":
                continue
            n, kind = o["instance_id"], o["params"]["spec"]["kind"]
            sites = [(i, mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_SITE, i)) for i in range(m.nsite)]
            sites = [(i, nm) for i, nm in sites if nm and nm.startswith(n + "/")]
            if kind == "well_plate" and not dst:
                dst = [(i, n, nm.split("slot_")[-1]) for i, nm in sites if "/slot_" in nm]
            elif kind == "tube_rack":
                src = [(i, n, nm.split("slot_")[-1]) for i, nm in sites if "/slot_" in nm] + src
            elif kind == "tube":
                src += [(i, n, nm.split("/")[-1]) for i, nm in sites]  # loose tubes only after the rack's slots
        # The policy practised with the SO-101 base at the scene's robot base_pose: observe from there for any arm.
        self._proto_obs_base = np.array(self.scene["robot"].get("base_pose", {}).get("pos", self.base), dtype=float)
        if not src and dst:
            src = dst[-4:]  # no tubes: the last wells stand in as sources
        self._proto = {"src": src[:4], "dst": dst, "i": 0, "hold": 0, "t0": float(self.data.time),
                       "reached": 0, "missed": 0, "err": 0.0, "prev_tcp": self.tcp().copy(), "push": np.zeros(3)}

    def _protocol_bring_in_reach(self) -> None:
        """Labware the arm cannot reach is moved toward it as one group (the layout between pieces is kept)."""
        if not self.labware:
            return
        lo, hi = ARMS[self.arm]["reach"] if self.menagerie else (0.12, self.l1 + self.l2 - 0.05)
        pos = {n: self.data.qpos[v["qadr"]:v["qadr"] + 3].copy() for n, v in self.labware.items()}
        r = [float(np.hypot(*(p[:2] - self.base[:2]))) for p in pos.values()]
        if max(r) <= hi - 0.06:
            return
        cx, cy = np.mean([p[0] for p in pos.values()]), np.mean([p[1] for p in pos.values()])
        span_y = max(abs(p[1] - cy) for p in pos.values()) + 0.07
        tx = self.base[0] + max(lo + 0.08, math.sqrt(max((hi - 0.1) ** 2 - span_y ** 2, 0.0)) - 0.07)
        dx, dy = tx - cx, self.base[1] - cy
        for n, v in self.labware.items():
            self.data.qpos[v["qadr"]] += dx
            self.data.qpos[v["qadr"] + 1] += dy
            self.data.qvel[v["vadr"]:v["vadr"] + 6] = 0
        mujoco.mj_forward(self.model, self.data)

    def _protocol_target(self, j: int):
        """Target ``j`` of the endless run: even = source (tube), odd = destination (well); (site, labware, slot, well?)."""
        P = self._proto
        t = j // 2
        if j % 2 == 0 and P["src"]:
            return (*P["src"][t % len(P["src"])], False)
        return (*P["dst"][t % len(P["dst"])], True)

    def _protocol_point(self, site: int) -> np.ndarray:
        return self.data.site_xpos[site] + np.array([0.0, 0.0, PROTO_HOVER])

    def protocol_control(self) -> None:
        """One step of a trained pipetting policy (``KoneProtocol-v0``): tip to a tube, hold (aspirate), tip to a
        well, hold (dispense), round and round over the plate. Observation = ``ProtocolWarpEnv._observe``."""
        try:
            if getattr(self, "_proto", None) is None:
                self._protocol_setup()
            P = self._proto
            if not P["dst"]:
                self.phase = "idle"
                return
            tcp = self.tcp().copy()
            vel = (tcp - P["prev_tcp"]) * CONTROL_HZ
            P["prev_tcp"] = tcp
            site, lab, slot, well = self._protocol_target(P["i"])
            tgt = self._protocol_point(site)
            nxt = self._protocol_point(self._protocol_target(P["i"] + 1)[0])
            err = tcp - tgt
            P["err"] = float(np.linalg.norm(err))
            tol = PROTO_TOL_WELL if well else PROTO_TOL_TUBE
            if np.linalg.norm(err[:2]) < tol and abs(err[2]) < PROTO_TOL_Z and np.linalg.norm(vel) < 0.05:
                P["hold"] += 1
            else:
                P["hold"] = 0
            stuck = self.data.time - P["t0"] > PROTO_STUCK_S
            if P["hold"] >= PROTO_HOLD or stuck:
                P["reached" if not stuck else "missed"] += 1
                P["i"] += 1
                P["hold"], P["t0"] = 0, float(self.data.time)
                site, lab, slot, well = self._protocol_target(P["i"])
                tgt = self._protocol_point(site)
                nxt = self._protocol_point(self._protocol_target(P["i"] + 1)[0])
            q = self.data.xquat[self.labware[lab]["body"]] if lab in self.labware else np.array([1.0, 0, 0, 0])
            yaw = _yaw(q)
            k = P["i"] % 8
            last = 1.0 if k == 7 else 0.0
            obs = np.concatenate([
                tcp - self.base, vel, self.sp - tcp, (tgt - tcp) * 10, (tgt - self.sp) * 10, (nxt - tcp) * (1 - last),
                P["push"], [1.0 if well else 0.0, P["hold"] / PROTO_HOLD, k / 8, last, math.sin(yaw), math.cos(yaw)],
            ]).astype(np.float32)
            a = np.clip((tgt - self.sp) / (PROTO_MAX_SPEED / CONTROL_HZ), -1, 1) if PROTO_SCRIPTED else self.policy.act(obs)
            sp = self.sp + np.clip(a[:3], -1, 1) * (PROTO_MAX_SPEED / CONTROL_HZ)
            lead = sp - tcp
            n = float(np.linalg.norm(lead))
            if n > PROTO_LEASH:
                sp = tcp + lead * (PROTO_LEASH / n)
            sp = np.clip(sp, [LAYOUT_LO[0], LAYOUT_LO[1], TABLE_Z + 0.005], [LAYOUT_HI[0], LAYOUT_HI[1], TABLE_Z + 0.40])
            self.sp = self._reach_clip(sp)
            self.grip = OPEN
            # Low-level Cartesian tracking (protocol mode): integrate the setpoint error so the arm's own steady-state
            # error (IK / actuator sag) is removed; the policy still observes the plain setpoint.
            P["eint"] = np.clip(P.get("eint", np.zeros(3)) + PROTO_KI * (self.sp - tcp), -0.05, 0.05)
            self.data.ctrl[:] = self.ik(self.sp + P["eint"], self.roll, OPEN)
            self.target = f"{lab}:{slot}"
            moving = P["hold"] == 0
            self.phase = ("to_well" if moving else "dispense") if well else ("to_tube" if moving else "aspirate")
        except Exception as e:  # noqa: BLE001  (a broken policy must not stop the session)
            self._proto = None
            self._fallback(f"practice run {self.policy.run_id} stopped working ({type(e).__name__}: {e})")

    def protocol_status(self) -> dict | None:
        P = getattr(self, "_proto", None)
        if P is None or self.policy is None or not self.policy.protocol:
            return None
        site, lab, slot, well = self._protocol_target(P["i"])
        return {"scripted": PROTO_SCRIPTED, "k": P["i"] // 2, "n": P["i"] // 2 + 1, "kind": "well" if well else "tube", "slot": slot, "labware": lab,
                "tip_error_mm": round(P["err"] * 1000, 1), "reached": P["reached"], "missed": P["missed"],
                "target_pos": [round(float(x), 4) for x in self.data.site_xpos[site]]}  # the opening (marker in the viewport)

    def _fallback(self, note: str) -> None:
        self.policy, self.policy_note = None, note
        self._detach()
        self.target = None
        self.sp = self.tcp().copy()
        self._set_phase("approach")
        self.manifest_revision += 1  # clients learn from the new manifest that the scripted planner drives now

    def step(self) -> None:
        """One 50 Hz control step."""
        if self.policy is not None and self.policy.protocol:
            self.protocol_control()
        elif self.policy is not None:
            self.policy_control()
        elif self.controller:
            self.control()
        self.data.xfrc_applied[:] = 0
        self.pushes = [p for p in self.pushes if p[2] > self.data.time]
        for bid, force, _ in self.pushes:
            self.data.xfrc_applied[bid, :3] += force
        mujoco.mj_step(self.model, self.data, nstep=int(round(1 / (CONTROL_HZ * self.model.opt.timestep))))

    # ------------------------------------------------------------------ contracts
    def state(self) -> dict:
        d, m = self.data, self.model
        bodies = {}
        for b in range(1, m.nbody):
            name = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, b)
            bodies[name] = {"pos": [round(float(x), 4) for x in d.xpos[b]], "quat": [round(float(x), 4) for x in d.xquat[b]]}
        if not self.controller:
            return self._state("parked", bodies)
        if self.policy is not None and self.policy.protocol:
            return self._state(self.phase, bodies)
        if self.policy is not None:
            phase = self.phase if self.phase in ("approach", "carry") else "idle"
            if phase == "idle" and len(self.packed()) < len(self.items):
                phase = "item_out_of_reach"
            return self._state(phase, bodies)
        if self.held and self.phase == "transport" and not self.reachable(self.carton_pos()):
            return self._state("waiting_for_carton", bodies)
        phase = "idle" if (self.target is None and self.held is None and self.phase == "approach") else self.phase
        if phase == "idle" and len(self.packed()) < len(self.items):
            phase = "item_out_of_reach"
        return self._state(phase, bodies)

    def _state(self, phase: str, bodies: dict) -> dict:
        d = self.data
        return {"schema": "sim_state/v1", "session_id": self.session_id, "t": round(float(d.time), 3), "bodies": bodies,
                "status": {"phase": phase, "items_packed": len(self.packed()), "items_total": len(self.items),
                           "target": self.target, "held": self.held, "manifest_revision": self.manifest_revision, **self.brain(),
                           **({"protocol": ps} if (ps := self.protocol_status()) else {})}}

    def apply_input(self, msg: dict) -> None:
        for ev in msg.get("events", []):
            kind, body = ev.get("type"), ev.get("body")
            if kind == "drag" and body in self.free:
                f = self.free[body]
                if self.held == body:
                    self._detach()
                pos = np.array(ev["target_pos"], dtype=float)
                pos[2] = max(pos[2], TABLE_Z + (0.0 if f.get("upright") else f["h"] / 2))
                pos[:2] = np.clip(pos[:2], LAYOUT_LO, LAYOUT_HI)
                self.data.qpos[f["qadr"]:f["qadr"] + 3] = pos
                if f.get("upright"):  # the carton and labware have their origin at their base and are set down level
                    self.data.qpos[f["qadr"] + 3:f["qadr"] + 7] = [1, 0, 0, 0]
                self.data.qvel[f["vadr"]:f["vadr"] + 6] = 0
            elif kind == "push" and body in self.free:
                force = np.clip(np.array(ev.get("force", [0, 0, 0]), dtype=float), -30, 30)
                self.pushes.append((self.free[body]["body"], force, self.data.time + min(float(ev.get("duration_s", 0.2)), 1.0)))
            elif kind == "spawn" and self.controller:
                self.spawn(ev.get("item_id"), ev.get("pos"))
            elif kind == "reset":
                self.reset()

    def _sync_scene(self) -> None:
        for o in self.scene["objects"]:
            f = self.free.get(o["instance_id"])
            if f:
                o["pose"] = {"pos": [float(x) for x in self.data.xpos[f["body"]]],
                             "quat": [float(x) for x in self.data.xquat[f["body"]]]}

    def spawn(self, item_id: str | None, pos=None) -> bool:
        item = next((i for i in self.scene.get("items", []) if i["item_id"] == item_id and i.get("accepted")), None)
        if item is None or len(self.items) >= 12:
            return False
        self._sync_scene()
        n = 0
        while f"part_{n}" in self.items:
            n += 1
        obj = item_object(check_item(item), n)
        tote = next((o for o in self.scene["objects"] if o["asset_id"].startswith("tote")), None)
        if tote is None:
            return False
        tp = tote["pose"]["pos"]
        obj["pose"]["pos"] = [float(x) for x in pos] if pos else [tp[0] + float(self.rng.uniform(-0.03, 0.03)),
                                                                   tp[1] + float(self.rng.uniform(-0.02, 0.02)), TABLE_Z + 0.16]
        self.scene["objects"].append(obj)
        keep = {"q": [float(self.data.qpos[a]) for a in self.jadr], "ctrl": self.data.ctrl.copy()}
        t = self.data.time
        self._build(keep_robot=keep)
        self.data.time = t
        return True

    def reset(self) -> None:
        self._build()


def randomise(scene: dict, rng: np.random.Generator, mass_scale: float = 1.0, shift_carton: bool = False) -> dict:
    """Domain randomisation shared by validation (and training): item poses, masses and the carton position."""
    s = copy.deepcopy(scene)
    for o in s["objects"]:
        if o["asset_id"].startswith("item_"):
            o["pose"]["pos"][0] += float(rng.uniform(-0.03, 0.03))
            o["pose"]["pos"][1] += float(rng.uniform(-0.025, 0.025))
            yaw = float(rng.uniform(-0.6, 0.6))
            o["pose"]["quat"] = [math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)]
            o["params"]["mass"] = o["params"]["mass"] * mass_scale * float(rng.uniform(0.9, 1.1))
        elif o["asset_id"].startswith("shipping_carton") and shift_carton:
            o["pose"]["pos"][0] += float(rng.uniform(-0.03, 0.04))
            o["pose"]["pos"][1] += float(rng.uniform(-0.03, 0.02))
    return s


def run_episode(scene: dict, seed: int, test: str = "nominal", max_s: float = 45.0, policy: Policy | None = None) -> dict:
    """One test episode. The test report runs the scripted planner; pass ``policy`` to test a trained policy instead."""
    rng = np.random.default_rng(seed)
    sim = StationSim(randomise(scene, rng, mass_scale=1.2 if test == "item_mass_plus_20pct" else 1.0,
                               shift_carton=test == "carton_shifted"), seed=seed, policy=policy)
    disturb = test == "live_disturbance"
    next_d = 2.0
    limit_hits = 0
    free = sim.model.jnt_limited == 0  # a joint without limits (a continuous joint on a Menagerie arm) has range 0 0
    lo, hi = np.where(free, -np.inf, sim.model.jnt_range[:, 0]), np.where(free, np.inf, sim.model.jnt_range[:, 1])
    hinge = sim.aj if sim.menagerie else [mujoco.mj_name2id(sim.model, mujoco.mjtObj.mjOBJ_JOINT, f"{sim.rn}/{j}") for j in JOINTS[:5]]
    t_done = None
    while sim.data.time < max_s:
        if disturb and sim.data.time >= next_d and sim.data.time < 25.0:
            next_d += float(rng.uniform(2.0, 4.0))
            if rng.random() < 0.6:
                loose = [n for n in sim.items if not sim.is_packed(n)]
                if loose:
                    n = loose[int(rng.integers(len(loose)))]
                    p = sim.item_pos(n)
                    sim.apply_input({"events": [{"type": "drag", "body": n, "target_pos": [
                        float(np.clip(p[0] + rng.uniform(-0.05, 0.05), 0.04, 0.17)),
                        float(np.clip(p[1] + rng.uniform(-0.05, 0.05), 0.15, 0.25)), TABLE_Z + 0.08]}]})
            elif sim.carton:
                sim.apply_input({"events": [{"type": "push", "body": sim.carton["name"],
                                             "force": [float(rng.uniform(-4, 4)), float(rng.uniform(-4, 4)), 0], "duration_s": 0.2}]})
        sim.step()
        q = np.array([sim.data.qpos[sim.model.jnt_qposadr[j]] for j in hinge])
        if np.any(q < lo[hinge] - 0.02) or np.any(q > hi[hinge] + 0.02):
            limit_hits += 1
        if len(sim.packed()) == len(sim.items) and sim.held is None:
            t_done = t_done or sim.data.time
            if sim.data.time - t_done > 1.0:  # "inside the place zone for 1.0 s"
                break
        else:
            t_done = None
    packed = len(sim.packed())
    return {"success": packed == len(sim.items), "packed": packed, "total": len(sim.items), "t": float(sim.data.time),
            "limit_hits": limit_hits, "controller": sim.brain()["controller"]}
