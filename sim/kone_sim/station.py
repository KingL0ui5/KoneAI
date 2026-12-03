"""Live packing-station simulation: MuJoCo physics + the scripted pick-and-place controller ("motion planner").

The controller re-plans from every item's current pose at each 50 Hz control step, so it reacts to drags, pushes
and spawned items. Grasping uses a weld constraint that switches on when the closed gripper is on the item
("grasp assist"): the arm carries the real payload, but finger-object friction is NOT simulated.

``StationSim`` drives the SO-101-class arm. Other robots (see ``robots.py``) subclass it and replace the robot
part only: ``HoldSim`` here for view-only robots, ``tidybot.TidyBotSim`` for the mobile picker. Use ``make_sim``.
"""

from __future__ import annotations

import copy
import math

import mujoco
import numpy as np

<<<<<<< HEAD
from kone_sim.robots import compile_mjcf, keyframe, robot_spec
from kone_sim.scene import JOINT_RANGE, TABLE_Z, WORKSPACE, arm_feasible, arm_ik, check_item, item_object, scene_to_mjcf
=======
from kone_sim.scene import (ARMS, DEFAULT_ROBOT, JOINT_RANGE, LAYOUT_HI, LAYOUT_LO, TABLE_Z, arm_base, arm_feasible, arm_ik, arm_info,
                            check_item, item_object, robot_model, scene_model)
>>>>>>> c1c92949adb08cd4727682f9d220ca9afbb0e3c6

CONTROL_HZ = 50
OPEN, CLOSED = 0.9, 0.0  # gripper joint targets
JOINTS = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper")
_CLIP_SCALES = sorted(np.linspace(0.3, 2.0, 69), key=lambda k: abs(k - 1.0))
_Q_LO = np.array([lo for lo, _ in JOINT_RANGE.values()]) + 0.03
_Q_HI = np.array([hi for _, hi in JOINT_RANGE.values()]) - 0.03
_GEOM_TYPES = {0: "plane", 2: "sphere", 3: "capsule", 5: "cylinder", 6: "box", 7: "mesh"}
<<<<<<< HEAD
_VISUAL_GROUPS = (0, 1, 2)  # Menagerie convention: collision-only geoms are in groups 3 and up
=======
>>>>>>> c1c92949adb08cd4727682f9d220ca9afbb0e3c6


def _yaw(q) -> float:
    w, x, y, z = q
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def _wrap(a: float, period: float = 2 * math.pi) -> float:
    return (a + period / 2) % period - period / 2


class StationSim:
    CONTROLLER = "scripted_motion_planner_v1"
    MAX_EPISODE_S = 45.0  # validation: time allowed to pack every item
    # Camera for the website, in the MuJoCo frame.
    VIEW = {"eye": [0.75, -0.75, 1.45], "target": [0.1, 0.0, 0.8]}

    def __init__(self, scene: dict, session_id: str = "local", seed: int = 0, controller: bool = True):
        """``controller=False`` is the layout-edit mode: physics and drags work, the robot stays parked."""
        self.scene = copy.deepcopy(scene)
        self.session_id = session_id
        self.controller = controller
        self.rng = np.random.default_rng(seed)
        self.pushes: list[tuple[int, np.ndarray, float]] = []
        self.manifest_revision = 0
        self._build()

    # ------------------------------------------------------------------ model
    def _build(self, keep_robot: dict | None = None) -> None:
<<<<<<< HEAD
        self.model = compile_mjcf(scene_to_mjcf(self.scene))
        self.data = mujoco.MjData(self.model)
        m = self.model
        self.rn = self.scene["robot"]["instance_id"]
        self.spec = robot_spec(self.scene["robot"].get("asset_id"))
        ws = self.scene.get("workspace", WORKSPACE)
        self.surface_z, self.ws_min, self.ws_max = float(ws["surface_z"]), ws["min"], ws["max"]
        self.base = np.array(self.scene["robot"]["base_pose"]["pos"], dtype=float)
        # Every joint of the robot (its bodies are named "<instance_id>/..."), for carrying its pose across a rebuild.
        robot_joints = [j for j in range(m.njnt) if (m.body(m.jnt_bodyid[j]).name or "").startswith(self.rn + "/")
                        and int(m.jnt_type[j]) in (int(mujoco.mjtJoint.mjJNT_HINGE), int(mujoco.mjtJoint.mjJNT_SLIDE))]
        self.robot_qadr = [int(m.jnt_qposadr[j]) for j in robot_joints]
        self._mesh_blob: bytes | None = None
        self._setup_robot()
=======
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
>>>>>>> c1c92949adb08cd4727682f9d220ca9afbb0e3c6
        self.items: dict[str, dict] = {}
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
                               "size": o["params"]["size"], "wall": o["params"]["wall"]}
        self.free = {**self.items, self.carton["name"]: self.carton}
        if keep_robot:
            for a, v in zip(self.robot_qadr, keep_robot["q"]):
                self.data.qpos[a] = v
            self.data.ctrl[:] = keep_robot["ctrl"]
            if self.menagerie:
                self.qcmd = self.data.qpos[self.aq].copy()
        elif self.menagerie:  # parked in the arm's own home pose
            self.data.ctrl[:] = self.ctrl_rest
            self.data.ctrl[self.act] = self.qcmd
        else:
            self._home()
        if not keep_robot:  # let the items come to rest in the tote before the robot starts
            mujoco.mj_step(m, self.data, nstep=int(1.2 / m.opt.timestep))
            self.data.time = 0.0
        mujoco.mj_forward(m, self.data)
<<<<<<< HEAD
=======
        self.sp = self.tcp().copy()
>>>>>>> c1c92949adb08cd4727682f9d220ca9afbb0e3c6
        self.phase, self.target, self.held = "approach", None, None
        self.phase_t = self.data.time
        self.skip: dict[str, float] = {}
        self._start()
        self.manifest_revision += 1

<<<<<<< HEAD
    # The three hooks below are the robot-specific part of a build; subclasses replace them (and ``control``).
    def _setup_robot(self) -> None:
        """Look up the robot's joints, tool site and grasp body in the freshly compiled model."""
        m = self.model
        p = self.scene["robot"]["params"]
        self.l1, self.l2 = p["upper_arm_length"], p["forearm_length"]
        self.site = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, f"{self.rn}/gripperframe")
        self.grip_body = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, f"{self.rn}/gripper")
        self.jadr = [m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, f"{self.rn}/{j}")] for j in JOINTS]

    def _home(self) -> None:
        """Put the robot in its starting pose and command it to stay there."""
        self.data.ctrl[:] = self.ik(np.array([0.18, 0.0, TABLE_Z + 0.16]), 0.0, OPEN)
        for a, v in zip(self.jadr, self.data.ctrl):
            self.data.qpos[a] = v

    def _start(self) -> None:
        """Reset the controller's own state once the scene has settled."""
        self.sp = self.data.site_xpos[self.site].copy()
        self.roll, self.grip, self.rel_yaw = 0.0, OPEN, 0.0

    def _body_name(self, b: int) -> str:
        return mujoco.mj_id2name(self.model, mujoco.mjtObj.mjOBJ_BODY, b) or f"body_{b}"

    def manifest(self) -> dict:
        """Geometry of every body. Mesh shapes (Menagerie robots) are named here and their vertex data is served
        separately as one binary buffer (``mesh_buffer``): float32 xyz vertices and uint32 triangle indices."""
        m = self.model
        bodies: dict[str, list] = {}
        meshes: dict[str, dict] = {}
        chunks: list[bytes] = []
        offset = 0
=======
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
>>>>>>> c1c92949adb08cd4727682f9d220ca9afbb0e3c6
        for g in range(m.ngeom):
            t = _GEOM_TYPES.get(int(m.geom_type[g]))
            if t is None or t == "plane" or m.geom_group[g] not in _VISUAL_GROUPS:
                continue
<<<<<<< HEAD
=======
            name = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, m.geom_bodyid[g]) or "world"
            if self.menagerie and name.startswith(f"{self.rn}/") and m.geom_group[g] == 3:
                continue  # Menagerie keeps collision shapes in group 3; only the visual ones are drawn
>>>>>>> c1c92949adb08cd4727682f9d220ca9afbb0e3c6
            rgba = m.mat_rgba[m.geom_matid[g]] if m.geom_matid[g] >= 0 else m.geom_rgba[g]
            geom = {"type": t, "size": [round(float(x), 5) for x in m.geom_size[g]],
                    "pos": [round(float(x), 5) for x in m.geom_pos[g]],
                    "quat": [round(float(x), 5) for x in m.geom_quat[g]],
                    "rgba": [round(float(x), 3) for x in rgba]}
            if t == "mesh":
                mid = int(m.geom_dataid[g])
<<<<<<< HEAD
                geom["mesh"] = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_MESH, mid) or f"mesh_{mid}"
                if geom["mesh"] not in meshes:
                    va, vn, fa, fn = (int(x) for x in (m.mesh_vertadr[mid], m.mesh_vertnum[mid], m.mesh_faceadr[mid], m.mesh_facenum[mid]))
                    verts, faces = m.mesh_vert[va:va + vn].astype("<f4").tobytes(), m.mesh_face[fa:fa + fn].astype("<u4").tobytes()
                    meshes[geom["mesh"]] = {"vertices": [offset, vn * 3], "faces": [offset + len(verts), fn * 3]}  # byte offset, count
                    chunks += [verts, faces]
                    offset += len(verts) + len(faces)
            bodies.setdefault(self._body_name(int(m.geom_bodyid[g])), []).append(geom)
        self._mesh_blob = b"".join(chunks)
        out = {"schema": "sim_manifest/v1", "session_id": self.session_id, "revision": self.manifest_revision,
               "bodies": bodies, "draggable": list(self.free), "control_hz": CONTROL_HZ,
               "mode": "live" if self.controller else "edit",
               "controller": self.CONTROLLER if self.controller else None, "grasp_assist": True,
               "spawnable": [i["item_id"] for i in self.scene.get("items", []) if i.get("accepted")] if self.controller else [],
               "robot": {"asset_id": self.spec.asset_id, "name": self.spec.name, "role": self.spec.role},
               "surface_z": self.surface_z, "view": self.VIEW}
        if meshes:
            out["meshes"], out["mesh_bytes"] = meshes, offset
        return out

    def mesh_buffer(self) -> bytes:
        if self._mesh_blob is None:
            self.manifest()
        return self._mesh_blob
=======
                geom["mesh"] = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_MESH, mid)
                if with_meshes and geom["mesh"] not in meshes:
                    v0, f0 = m.mesh_vertadr[mid], m.mesh_faceadr[mid]
                    meshes[geom["mesh"]] = {"vertices": np.round(m.mesh_vert[v0:v0 + m.mesh_vertnum[mid]], 4).ravel().tolist(),
                                            "faces": m.mesh_face[f0:f0 + m.mesh_facenum[mid]].ravel().tolist()}
            bodies.setdefault(name, []).append(geom)
        return {"schema": "sim_manifest/v1", "session_id": self.session_id, "revision": self.manifest_revision,
                "bodies": bodies, "meshes": meshes, "robot": self.arm, "draggable": list(self.free), "control_hz": CONTROL_HZ,
                "mode": "live" if self.controller else "edit",
                "controller": "scripted_motion_planner_v1" if self.controller else None, "grasp_assist": True,
                "spawnable": [i["item_id"] for i in self.scene.get("items", []) if i.get("accepted")] if self.controller else []}
>>>>>>> c1c92949adb08cd4727682f9d220ca9afbb0e3c6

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
<<<<<<< HEAD
=======
        if not self.menagerie:  # a Menagerie arm keeps its tool heading fixed, so the item keeps the yaw it was picked with
            pan = d.qpos[self.jadr[0]]
            self.rel_yaw = _yaw(d.xquat[it["body"]]) - (pan - d.qpos[self.jadr[4]])
>>>>>>> c1c92949adb08cd4727682f9d220ca9afbb0e3c6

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
                 and self.reachable(self.item_pos(n)) and self.item_pos(n)[2] > self.surface_z - 0.05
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
                        d = self.data  # remember how the item is turned in the gripper, to square it to the carton
                        self.rel_yaw = _yaw(d.xquat[self.items[self.target]["body"]]) - (d.qpos[self.jadr[0]] - d.qpos[self.jadr[4]])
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

    def step(self) -> None:
        """One 50 Hz control step."""
        if self.controller:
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
            bodies[self._body_name(b)] = {"pos": [round(float(x), 4) for x in d.xpos[b]], "quat": [round(float(x), 4) for x in d.xquat[b]]}
        return self._state(self._phase_label() if self.controller else "parked", bodies)

    def _phase_label(self) -> str:
        """The phase reported to the browser while the controller runs."""
        if self.held and self.phase == "transport" and not self.reachable(self.carton_pos()):
            return "waiting_for_carton"
        phase = "idle" if (self.target is None and self.held is None and self.phase == "approach") else self.phase
        if phase == "idle" and len(self.packed()) < len(self.items):
            phase = "item_out_of_reach"
        return phase

    def _state(self, phase: str, bodies: dict) -> dict:
        d = self.data
        return {"schema": "sim_state/v1", "session_id": self.session_id, "t": round(float(d.time), 3), "bodies": bodies,
                "status": {"phase": phase, "items_packed": len(self.packed()), "items_total": len(self.items),
                           "target": self.target, "held": self.held, "manifest_revision": self.manifest_revision}}

    def apply_input(self, msg: dict) -> None:
        for ev in msg.get("events", []):
            kind, body = ev.get("type"), ev.get("body")
            if kind == "drag" and body in self.free:
                f = self.free[body]
                if self.held == body:
                    self._detach()
                pos = np.array(ev["target_pos"], dtype=float)
                pos[2] = max(pos[2], self.surface_z + (0.0 if f is self.carton else f["h"] / 2))
                pos[:2] = np.clip(pos[:2], self.ws_min, self.ws_max)
                self.data.qpos[f["qadr"]:f["qadr"] + 3] = pos
                if f is self.carton:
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
        tote = next(o for o in self.scene["objects"] if o["asset_id"].startswith("tote"))
        tp = tote["pose"]["pos"]
        obj = item_object(check_item(item), n, tp)
        obj["pose"]["pos"] = [float(x) for x in pos] if pos else [tp[0] + float(self.rng.uniform(-0.03, 0.03)),
                                                                   tp[1] + float(self.rng.uniform(-0.02, 0.02)), tp[2] + 0.16]
        self.scene["objects"].append(obj)
        keep = {"q": [float(self.data.qpos[a]) for a in self.robot_qadr], "ctrl": self.data.ctrl.copy()}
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


class HoldSim(StationSim):
    """View-only robots: the base is pinned by the scene compiler and the joints hold the model's standing pose.
    The station is live (items can be dragged and pushed around it) but the robot does nothing."""

    CONTROLLER = "none"
    VIEW = {"eye": [0.9, -2.6, 1.7], "target": [-0.5, 0.0, 0.7]}

    def _setup_robot(self) -> None:
        kf = keyframe(self.spec.asset_id)
        self._pose = {int(self.model.joint(f"{self.rn}/{j}").qposadr[0]): q for j, q in kf.joints.items()}
        self._hold = {self.model.actuator(f"{self.rn}/{a}").id: v for a, v in kf.ctrl.items()}

    def _home(self) -> None:
        for adr, q in self._pose.items():
            self.data.qpos[adr:adr + len(q)] = q
        self.control()

    def _start(self) -> None:
        pass

    def control(self) -> None:
        for act, value in self._hold.items():
            self.data.ctrl[act] = value

    def reachable(self, pos) -> bool:
        return False

    def _phase_label(self) -> str:
        return "standing"


def make_sim(scene: dict, session_id: str = "local", seed: int = 0, controller: bool = True) -> StationSim:
    """The simulation class for the scene's robot."""
    role = robot_spec(scene["robot"].get("asset_id")).role
    if role == "view_only":
        return HoldSim(scene, session_id, seed, controller)
    if role == "mobile_picker":
        from kone_sim.tidybot import TidyBotSim
        return TidyBotSim(scene, session_id, seed, controller)
    return StationSim(scene, session_id, seed, controller)


def run_episode(scene: dict, seed: int, test: str = "nominal", max_s: float | None = None) -> dict:
    rng = np.random.default_rng(seed)
    sim = make_sim(randomise(scene, rng, mass_scale=1.2 if test == "item_mass_plus_20pct" else 1.0,
                             shift_carton=test == "carton_shifted"), seed=seed)
    max_s = max_s or sim.MAX_EPISODE_S
    disturb = test == "live_disturbance"
    next_d = 2.0
    limit_hits = 0
    lo, hi = sim.model.jnt_range[:, 0], sim.model.jnt_range[:, 1]
<<<<<<< HEAD
    # Joint-limit check: the SO-101's five arm joints (other robots have continuous joints and are not checked).
    hinge = [mujoco.mj_name2id(sim.model, mujoco.mjtObj.mjOBJ_JOINT, f"{sim.rn}/{j}") for j in JOINTS[:5]] if sim.spec.role == "table_arm" else []
    tx, ty, tz = next(o for o in sim.scene["objects"] if o["asset_id"].startswith("tote"))["pose"]["pos"]
=======
    hinge = sim.aj if sim.menagerie else [mujoco.mj_name2id(sim.model, mujoco.mjtObj.mjOBJ_JOINT, f"{sim.rn}/{j}") for j in JOINTS[:5]]
>>>>>>> c1c92949adb08cd4727682f9d220ca9afbb0e3c6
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
                        float(np.clip(p[0] + rng.uniform(-0.05, 0.05), tx - 0.06, tx + 0.07)),  # stays inside the tote
                        float(np.clip(p[1] + rng.uniform(-0.05, 0.05), ty - 0.05, ty + 0.05)), tz + 0.08]}]})
            else:
                sim.apply_input({"events": [{"type": "push", "body": sim.carton["name"],
                                             "force": [float(rng.uniform(-4, 4)), float(rng.uniform(-4, 4)), 0], "duration_s": 0.2}]})
        sim.step()
        q = np.array([sim.data.qpos[sim.model.jnt_qposadr[j]] for j in hinge])
        if hinge and (np.any(q < lo[hinge] - 0.02) or np.any(q > hi[hinge] + 0.02)):
            limit_hits += 1
        if len(sim.packed()) == len(sim.items) and sim.held is None:
            t_done = t_done or sim.data.time
            if sim.data.time - t_done > 1.0:  # "inside the place zone for 1.0 s"
                break
        else:
            t_done = None
    packed = len(sim.packed())
    return {"success": packed == len(sim.items), "packed": packed, "total": len(sim.items), "t": float(sim.data.time),
            "limit_hits": limit_hits}
