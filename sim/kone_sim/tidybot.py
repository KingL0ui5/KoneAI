"""Mobile pick-and-place with the Stanford TidyBot (holonomic base + Kinova Gen3 + Robotiq 2F-85): a scripted
proof of concept on top of ``StationSim``.

The base drives to stand in front of an item, the arm picks it top-down, the base drives to the carton and the arm
sets it down. Grasping is the station's grasp-assist weld, switched on when a finger touches the item as the
gripper closes. The base is the Menagerie model's three position-driven joints (x, y, heading), so "driving" is a
straight-line move of those targets: no wheels, no path planning, no obstacle avoidance.
"""

from __future__ import annotations

import math

import mujoco
import numpy as np

from kone_sim.robots import keyframe
from kone_sim.station import StationSim

BASE_JOINTS = ["joint_x", "joint_y", "joint_th"]
GEN3_JOINTS = [f"joint_{i}" for i in range(1, 8)]
FINGERS_OPEN, FINGERS_CLOSED = 0.0, 255.0  # Robotiq 2F-85 command range
DRIVER_RANGE = 0.8  # rad of finger driver joint travel over that command range
STANDOFF = 0.45  # base centre to target, metres: keeps the target inside the Gen3's top-down reach
STOW_AHEAD, STOW_Z = 0.25, 0.8  # gripper tip while driving: metres ahead of the base centre, height
HOVER = 0.12  # tip height above an item before descending
# The fingertips reach 3.0 cm past the pinch site when open and 4.3 cm when closed. Stopping this far above the
# item leaves the open fingers hovering over it, so they touch it only as they close.
TIP_PAST, PRESS = 0.044, 0.005
CLEAR = 0.13  # height above the bench at which a held item's underside travels (tote and carton walls are lower)
ORIENT_WEIGHT = 0.3  # rad of tool tilt traded against metres of tip error
DOWN = np.array([0.0, 0.0, -1.0])

# (phase reported in sim_state.status, duration in seconds)
PHASES = [("driving", 3.0), ("reaching", 1.2), ("descending", 0.8), ("grasping", 0.6), ("lifting", 0.8), ("stowing", 1.0),
          ("carrying", 3.0), ("moving", 1.2), ("lowering", 0.8), ("releasing", 0.4), ("retreating", 1.0)]
REPLAN = ("driving", "reaching", "descending")  # a moved item restarts the cycle in these phases
HOLDING = ("lifting", "stowing", "carrying", "moving", "lowering")  # the item must still be in the gripper


def _smoothstep(s: float) -> float:
    s = min(max(s, 0.0), 1.0)
    return s * s * (3 - 2 * s)


class TidyBotSim(StationSim):
    CONTROLLER = "scripted_mobile_picker_v1"
    MAX_EPISODE_S = 90.0  # about 14 s per item with the drive between the benches
    VIEW = {"eye": [3.4, -0.6, 2.2], "target": [0.0, 0.0, 0.5]}

    def _setup_robot(self) -> None:
        m, rn = self.model, self.rn
        joints = [m.joint(f"{rn}/{j}").id for j in BASE_JOINTS + GEN3_JOINTS]
        self.qadr = np.array([m.jnt_qposadr[j] for j in joints])
        self.arm_qadr = self.qadr[3:]
        self.arm_dof = np.array([m.jnt_dofadr[j] for j in joints[3:]])
        limited = m.jnt_limited[joints[3:]].astype(bool)  # four of the seven arm joints turn without limit
        self.arm_lo = np.where(limited, m.jnt_range[joints[3:], 0], -np.inf)
        self.arm_hi = np.where(limited, m.jnt_range[joints[3:], 1], np.inf)
        self.acts = [m.actuator(f"{rn}/{j}").id for j in BASE_JOINTS + GEN3_JOINTS]
        self.fingers = m.actuator(f"{rn}/fingers_actuator").id
        self.driver_qadr = int(m.joint(f"{rn}/right_driver_joint").qposadr[0])
        self.site = m.site(f"{rn}/pinch_site").id
        self.grip_body = m.body(f"{rn}/{self.spec.grasp_body}").id
        self.hand = {self.grip_body}  # the Robotiq: its base body and everything attached to it
        for b in range(self.grip_body + 1, m.nbody):
            if m.body_parentid[b] in self.hand:
                self.hand.add(b)
        # Where the base joints' zero sits in the world (the scene's robot.base_pose).
        base_body = m.jnt_bodyid[joints[0]]
        w, _, _, z = m.body_quat[base_body]
        self.origin, self.yaw0 = m.body_pos[base_body][:2].copy(), 2 * math.atan2(z, w)
        self._ik = mujoco.MjData(m)
        # Driving pose: gripper pointing down, above bench height just ahead of the base, so the arm clears the
        # bench edge on the way in and out. Solved from Menagerie's folded "retract" pose.
        retract = np.array([keyframe(self.spec.asset_id).joints[j][0] for j in GEN3_JOINTS])
        ahead = self.origin + STOW_AHEAD * np.array([math.cos(self.yaw0), math.sin(self.yaw0)])
        self.stow = self._solve_arm(np.array([*ahead, STOW_Z]), np.zeros(3), retract)

    def _home(self) -> None:
        d = self.data
        d.qpos[self.arm_qadr] = self.stow
        d.ctrl[self.acts] = d.qpos[self.qadr]
        d.ctrl[self.fingers] = FINGERS_OPEN

    def _start(self) -> None:
        self.q_start = self.q_goal = self.data.qpos[self.qadr].copy()
        self.idx, self.fingers_cmd, self.misses = 0, FINGERS_OPEN, 0
        self._pick_park = self._place_park = self.q_goal[:3].copy()

    # ------------------------------------------------------------------ kinematics
    def reachable(self, pos) -> bool:
        """The base can drive anywhere along the benches, so anything inside the workspace can be reached."""
        return bool(np.all(np.asarray(pos)[:2] >= self.ws_min) and np.all(np.asarray(pos)[:2] <= self.ws_max))

    def _park(self, target: np.ndarray) -> np.ndarray:
        """Base joint targets to stand STANDOFF short of a world point, facing it along the y axis."""
        side = 1.0 if target[1] >= self.origin[1] else -1.0  # approach from the robot's starting side
        dx, dy = target[0] - self.origin[0], target[1] - side * STANDOFF - self.origin[1]
        c, s = math.cos(-self.yaw0), math.sin(-self.yaw0)
        return np.array([c * dx - s * dy, s * dx + c * dy, side * math.pi / 2 - self.yaw0])

    def _solve_arm(self, tip: np.ndarray, base: np.ndarray, seed: np.ndarray) -> np.ndarray:
        """Damped least squares on the seven arm joints: tip at the target, tool pointing straight down."""
        m, d = self.model, self._ik
        d.qpos[:] = self.data.qpos
        d.qpos[self.qadr[:3]] = base
        d.qpos[self.arm_qadr] = seed
        jp, jr = np.zeros((3, m.nv)), np.zeros((3, m.nv))
        for _ in range(100):
            mujoco.mj_kinematics(m, d)
            mujoco.mj_comPos(m, d)
            e_pos = tip - d.site_xpos[self.site]
            e_rot = np.cross(d.site_xmat[self.site].reshape(3, 3)[:, 2], DOWN)
            if np.linalg.norm(e_pos) < 1e-4 and np.linalg.norm(e_rot) < 1e-3:
                break
            mujoco.mj_jacSite(m, d, jp, jr, self.site)
            J = np.vstack([jp[:, self.arm_dof], ORIENT_WEIGHT * jr[:, self.arm_dof]])
            dq = J.T @ np.linalg.solve(J @ J.T + 1e-4 * np.eye(6), np.concatenate([e_pos, ORIENT_WEIGHT * e_rot]))
            dq *= min(1.0, 0.3 / max(np.abs(dq).max(), 1e-9))
            d.qpos[self.arm_qadr] = np.clip(d.qpos[self.arm_qadr] + dq, self.arm_lo, self.arm_hi)
        return d.qpos[self.arm_qadr].copy()

    def _touching(self, n: str) -> bool:
        """True if any part of the gripper is in contact with the item."""
        m, d, body = self.model, self.data, self.items[n]["body"]
        for c in d.contact[:d.ncon]:
            b1, b2 = m.geom_bodyid[c.geom1], m.geom_bodyid[c.geom2]
            if (b1 == body and b2 in self.hand) or (b2 == body and b1 in self.hand):
                return True
        return False

    # ------------------------------------------------------------------ controller
    def _goal(self, phase: str) -> np.ndarray:
        """Joint targets (base x, y, heading + seven arm joints) to reach by the end of a phase."""
        it = self.items[self.target]
        if phase == "driving":
            self._pick_park = self._park(self.item_pos(self.target))
        elif phase == "carrying":
            self._place_park = self._park(self.carton_pos())
        base = self._place_park if phase in ("carrying", "moving", "lowering", "releasing", "retreating") else self._pick_park
        if phase in ("driving", "stowing", "carrying", "retreating"):
            return np.concatenate([base, self.stow])
        if phase in ("reaching", "descending", "grasping"):
            top = self.item_pos(self.target) + [0, 0, it["h"] / 2]
            tip = top + [0, 0, HOVER if phase == "reaching" else TIP_PAST - PRESS]
        else:
            # While held, the item hangs a fixed distance below the tip; plan with its underside.
            hang = float(self.tcp()[2] - self.item_pos(self.target)[2]) + it["h"] / 2
            if phase == "lifting":
                tip = np.array([*self.tcp()[:2], self.surface_z + CLEAR + hang])
            else:
                cp = self.carton_pos()
                rest = max([cp[2] + 0.012] + [self.item_pos(n)[2] + self.items[n]["h"] / 2 for n in self.packed()])
                tip = np.array([cp[0], cp[1], (self.surface_z + CLEAR if phase == "moving" else rest + 0.01) + hang])
        seed = self.stow if phase in ("reaching", "moving") else self.q_goal[3:]
        return np.concatenate([base, self._solve_arm(tip, base, seed)])

    def _begin(self) -> None:
        """Start a pick cycle on the next item (top of the pile first), or wait where we are."""
        self._detach()
        self.target = self._pick_target()
        self.idx, self.phase_t = 0, self.data.time
        self.fingers_cmd = FINGERS_OPEN
        self.q_start = self.data.qpos[self.qadr].copy()
        self.q_goal = self.q_start
        if self.target is None:
            self.q_goal = np.concatenate([self.q_start[:3], self.stow])
        else:
            self.anchor = self.item_pos(self.target).copy()
            self.q_goal = self._goal("driving")

    def control(self) -> None:
        d, t = self.data, self.data.time
        if self.target is None:
            if self._pick_target() is not None:
                self._begin()
        elif PHASES[self.idx][0] in REPLAN and np.linalg.norm(self.item_pos(self.target) - self.anchor) > 0.03:
            self._begin()  # the item was moved: go after it
        elif PHASES[self.idx][0] in HOLDING and self.held is None:
            self._begin()  # the item was taken out of the gripper
        name, duration = PHASES[self.idx] if self.target else ("approach", 1.5)
        self.phase = name
        s = _smoothstep((t - self.phase_t) / duration)
        d.ctrl[self.acts] = self.q_start + (self.q_goal - self.q_start) * s
        if name == "grasping" and self.held is None:
            self.fingers_cmd = FINGERS_CLOSED
            if self._touching(self.target):
                self._attach(self.target)
                # Stop closing where the fingers met the item instead of squeezing the welded item.
                self.fingers_cmd = FINGERS_CLOSED * float(d.qpos[self.driver_qadr]) / DRIVER_RANGE
        d.ctrl[self.fingers] = self.fingers_cmd
        if self.target is None or t - self.phase_t < duration:
            return
        if name == "grasping" and self.held is None:  # closed on nothing: try another item for a moment
            self.misses += 1
            self.skip[self.target] = t + 2.0
            return self._begin()
        self.idx += 1
        if self.idx >= len(PHASES):
            return self._begin()
        self.phase_t, self.q_start = t, self.q_goal
        if PHASES[self.idx][0] == "releasing":  # let go and open, holding still
            self._detach()
            self.fingers_cmd = FINGERS_OPEN
        else:
            self.q_goal = self._goal(PHASES[self.idx][0])

    def _phase_label(self) -> str:
        if self.target is None:
            return "idle" if len(self.packed()) == len(self.items) else "item_out_of_reach"
        return self.phase
