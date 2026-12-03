"""The palletiser-class arm: five joints, vacuum cup, preset link lengths. Geometry and IK live here so the
MJCF, the controller and the spec card can never disagree."""

from __future__ import annotations

import math
from dataclasses import dataclass

# Link-length presets (metres). Presets, not sliders, so tuned configurations can be reused.
ARM_PRESETS: dict[str, list[float]] = {
    "upper_arm_length": [0.9, 1.1, 1.3],
    "forearm_length": [0.9, 1.1, 1.3],
}
DEFAULT_ARM = {"upper_arm_length": 1.1, "forearm_length": 1.1}

PEDESTAL_H = 0.5
SHOULDER_Z = 0.8  # above the base plate
TOOL_LEN = 0.3
CUP_RADIUS = 0.05

# Joint torque limits (N m). Design assumptions for this simulated arm, not measured hardware values.
TORQUE_LIMIT = {"j1": 1500.0, "j2": 1200.0, "j3": 600.0, "j4": 150.0, "j5": 60.0}
# Share of the shoulder's static torque budget we allow the payload to use, leaving the rest for acceleration.
PAYLOAD_MARGIN = 0.35
JOINTS = ["j1", "j2", "j3", "j4", "j5"]
HOME = [0.0, -0.35, 1.5, math.pi + 0.35 - 1.5, 0.0]

# Item envelope for the vacuum cup.
MIN_FACE_M = 0.06
MAX_SIZE_M = 0.8


@dataclass(frozen=True)
class Arm:
    upper: float
    fore: float

    @classmethod
    def from_params(cls, params: dict[str, float]) -> "Arm":
        return cls(params.get("upper_arm_length", DEFAULT_ARM["upper_arm_length"]), params.get("forearm_length", DEFAULT_ARM["forearm_length"]))

    @property
    def reach(self) -> float:
        return self.upper + self.fore

    @property
    def payload_kg(self) -> float:
        """Static payload at full horizontal reach, from the shoulder torque limit."""
        return round(PAYLOAD_MARGIN * TORQUE_LIMIT["j2"] / (9.81 * self.reach), 1)

    def ik(self, x: float, y: float, z: float, yaw: float = 0.0) -> list[float] | None:
        """Joint angles putting the cup face at (x, y, z) in the base frame, tool pointing straight down.

        `yaw` is the cup's rotation about world z. Returns None when the point is out of reach.
        """
        q1 = math.atan2(y, x)
        wr, wz = math.hypot(x, y), z + TOOL_LEN - SHOULDER_Z
        d = math.hypot(wr, wz)
        if d > 0.985 * self.reach or d < abs(self.upper - self.fore) + 0.25 or wr < 0.3:
            return None
        q3 = math.acos((d * d - self.upper**2 - self.fore**2) / (2 * self.upper * self.fore))
        q2 = math.atan2(wr, wz) - math.atan2(self.fore * math.sin(q3), self.upper + self.fore * math.cos(q3))
        q4 = math.pi - q2 - q3
        return [q1, q2, q3, q4, q1 - yaw]

    def mjcf(self, prefix: str, pos: tuple[float, float, float], yaw: float, color: str = "1 0.31 0.18 1") -> str:
        dark, steel = "0.15 0.16 0.19 1", "0.78 0.79 0.82 1"
        u, f = self.upper, self.fore
        return f"""
    <body name="{prefix}/base" pos="{pos[0]:.4f} {pos[1]:.4f} {pos[2]:.4f}" euler="0 0 {yaw:.5f}">
      <geom class="arm" type="box" size="0.4 0.4 0.03" pos="0 0 0.03" rgba="{dark}"/>
      <geom class="arm" type="cylinder" size="0.24 {PEDESTAL_H / 2 - 0.03:.3f}" pos="0 0 {PEDESTAL_H / 2 + 0.03:.3f}" rgba="{dark}"/>
      <body name="{prefix}/turret" pos="0 0 {PEDESTAL_H}" gravcomp="1">
        <joint name="j1" axis="0 0 1" range="-3.1 3.1"/>
        <geom class="arm" type="cylinder" size="0.27 0.07" pos="0 0 0.07" mass="40" rgba="{color}"/>
        <geom class="arm" type="box" size="0.17 0.2 0.14" pos="0 0 0.26" mass="40" rgba="{color}"/>
        <body name="{prefix}/upper_arm" pos="0 0 {SHOULDER_Z - PEDESTAL_H}" gravcomp="1">
          <joint name="j2" axis="0 1 0" range="-1.6 2.3"/>
          <geom class="arm" type="cylinder" size="0.15 0.23" euler="1.5708 0 0" mass="12" rgba="{dark}"/>
          <geom class="arm" type="capsule" size="0.1" fromto="0 0 0 0 0 {u}" mass="38" rgba="{color}"/>
          <body name="{prefix}/forearm" pos="0 0 {u}" gravcomp="1">
            <joint name="j3" axis="0 1 0" range="0.05 2.95"/>
            <geom class="arm" type="cylinder" size="0.12 0.16" euler="1.5708 0 0" mass="8" rgba="{dark}"/>
            <geom class="arm" type="capsule" size="0.075" fromto="0 0 0 0 0 {f}" mass="22" rgba="{color}"/>
            <body name="{prefix}/wrist" pos="0 0 {f}" gravcomp="1">
              <joint name="j4" axis="0 1 0" range="-1.4 3.6"/>
              <geom class="arm" type="cylinder" size="0.08 0.1" euler="1.5708 0 0" mass="3" rgba="{dark}"/>
              <geom class="arm" type="capsule" size="0.045" fromto="0 0 0 0 0 {TOOL_LEN - 0.09}" mass="4" rgba="{steel}"/>
              <body name="{prefix}/cup" pos="0 0 {TOOL_LEN - 0.04}" gravcomp="1">
                <joint name="j5" axis="0 0 1" range="-6.6 6.6"/>
                <geom class="arm" type="cylinder" size="0.09 0.012" pos="0 0 -0.012" mass="1" rgba="{dark}"/>
                <geom name="{prefix}/cup_pad" class="cup" type="cylinder" size="{CUP_RADIUS} 0.02" pos="0 0 0.02" mass="1" rgba="0.1 0.1 0.12 1"/>
                <site name="tcp" pos="0 0 0.04" size="0.01"/>
              </body>
            </body>
          </body>
        </body>
      </body>
    </body>"""

    @staticmethod
    def actuators() -> str:
        gains = {"j1": (60000, 9000), "j2": (80000, 12000), "j3": (40000, 5000), "j4": (6000, 500), "j5": (800, 60)}
        return "\n".join(
            f'    <position name="{j}_pos" joint="{j}" kp="{kp}" kv="{kv}" forcerange="{-TORQUE_LIMIT[j]} {TORQUE_LIMIT[j]}"/>' for j, (kp, kv) in gains.items()
        )


def check_item(size_m: tuple[float, float, float], mass_kg: float, arm: Arm) -> str | None:
    """Why the arm can't handle this item, or None when it can."""
    if max(size_m) > MAX_SIZE_M:
        return f"larger than the {MAX_SIZE_M * 100:.0f} cm limit for this robot"
    if min(size_m[0], size_m[1]) < MIN_FACE_M:
        return f"top face is narrower than the {MIN_FACE_M * 100:.0f} cm the vacuum cup needs"
    if mass_kg > arm.payload_kg:
        return f"heavier than the {arm.payload_kg} kg payload at these link lengths"
    return None
