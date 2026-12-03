"""Goal-reaching task for a fixed-base arm.

Requirements on the model: a site at the end effector (default ``"fingertip"``),
a mocap body for the goal (default ``"target"``) and a body marking the centre
of the workspace (default ``"shoulder"``).

Reward = -distance - ctrl_cost_weight * |a|^2 + success_bonus * (distance < success_threshold)
"""

from __future__ import annotations

from typing import Any

import mujoco
import numpy as np

from kone_sim.envs.base import MujocoTemplateEnv


class ReachEnv(MujocoTemplateEnv):
    def __init__(
        self,
        xml_file: str = "arm.xml",
        fingertip_site: str = "fingertip",
        target_body: str = "target",
        workspace_center_body: str = "shoulder",
        target_radius_range: tuple[float, float] = (0.2, 0.55),
        target_min_z: float = 0.05,
        ctrl_cost_weight: float = 0.01,
        success_threshold: float = 0.05,
        success_bonus: float = 0.0,
        frame_skip: int = 4,
        reset_noise_scale: float = 0.05,
        camera_name: str | None = "overview",
        **kwargs: Any,
    ) -> None:
        self.fingertip_site = fingertip_site
        self.target_body = target_body
        self.workspace_center_body = workspace_center_body
        self.target_radius_range = tuple(float(v) for v in target_radius_range)
        self.target_min_z = target_min_z
        self.ctrl_cost_weight = ctrl_cost_weight
        self.success_threshold = success_threshold
        self.success_bonus = success_bonus
        super().__init__(
            xml_file,
            frame_skip=frame_skip,
            reset_noise_scale=reset_noise_scale,
            camera_name=camera_name,
            **kwargs,
        )

    def _setup(self) -> None:
        m = self.model
        self._tip_id = self.site_id(self.fingertip_site)
        target_id = self.body_id(self.target_body)
        self._mocap_id = int(m.body_mocapid[target_id])
        if self._mocap_id < 0:
            raise ValueError(f"Body {self.target_body!r} must be declared with mocap=\"true\"")
        self._center_id = self.body_id(self.workspace_center_body)
        self._hinge_qpos = np.array(
            [m.jnt_qposadr[j] for j in range(m.njnt) if m.jnt_type[j] == mujoco.mjtJoint.mjJNT_HINGE], dtype=int
        )
        self._other_qpos = np.setdiff1d(np.arange(m.nq), self._hinge_qpos)

    @property
    def fingertip(self) -> np.ndarray:
        return self.data.site_xpos[self._tip_id]

    @property
    def target(self) -> np.ndarray:
        return self.data.mocap_pos[self._mocap_id]

    def _reset_task(self) -> None:
        mujoco.mj_kinematics(self.model, self.data)  # update body positions for the workspace centre
        center = self.data.xpos[self._center_id].copy()
        rng = self.np_random
        for _ in range(100):
            direction = rng.standard_normal(3)
            direction /= np.linalg.norm(direction) + 1e-8
            radius = rng.uniform(*self.target_radius_range)
            goal = center + radius * direction
            if goal[2] >= self.target_min_z:
                break
        goal[2] = max(goal[2], self.target_min_z)
        self.data.mocap_pos[self._mocap_id] = goal

    def _get_obs(self) -> np.ndarray:
        qpos = self.data.qpos
        return np.concatenate(
            [
                np.cos(qpos[self._hinge_qpos]),
                np.sin(qpos[self._hinge_qpos]),
                qpos[self._other_qpos],
                self.data.qvel,
                self.fingertip,
                self.target,
                self.target - self.fingertip,
            ]
        ).astype(np.float64)

    def _compute_reward(self, action: np.ndarray, pre_step: dict[str, Any]) -> tuple[float, dict[str, Any]]:
        distance = float(np.linalg.norm(self.target - self.fingertip))
        success = distance < self.success_threshold
        ctrl_cost = self.ctrl_cost_weight * float(np.sum(np.square(action)))
        reward = -distance - ctrl_cost + self.success_bonus * float(success)
        return reward, {"distance": distance, "is_success": success, "reward_ctrl": -ctrl_cost}
