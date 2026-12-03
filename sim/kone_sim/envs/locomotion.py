"""Generic "run forward without falling" task for any legged MJCF model.

Works with planar roots (slide/hinge joints, e.g. the hopper) and free-joint
roots (quadruped, humanoid). Requirements on the model: a root body (default
``"torso"``) and at least one actuator.

Reward = forward_reward_weight * v_x + healthy_reward * healthy - ctrl_cost_weight * |a|^2
"""

from __future__ import annotations

from typing import Any

import mujoco
import numpy as np

from kone_sim.envs.base import MujocoTemplateEnv


class LocomotionEnv(MujocoTemplateEnv):
    def __init__(
        self,
        xml_file: str = "hopper.xml",
        root_body: str = "torso",
        forward_reward_weight: float = 1.0,
        ctrl_cost_weight: float = 1e-3,
        healthy_reward: float = 1.0,
        healthy_z_range: tuple[float, float] = (0.2, float("inf")),
        max_tilt: float | None = None,
        terminate_when_unhealthy: bool = True,
        exclude_root_xy_from_obs: bool = True,
        qvel_clip: float | None = 10.0,
        frame_skip: int = 5,
        reset_noise_scale: float = 0.1,
        camera_name: str | None = "track",
        **kwargs: Any,
    ) -> None:
        self.root_body = root_body
        self.forward_reward_weight = forward_reward_weight
        self.ctrl_cost_weight = ctrl_cost_weight
        self.healthy_reward = healthy_reward
        self.healthy_z_range = tuple(float(v) for v in healthy_z_range)
        self.max_tilt = max_tilt
        self.terminate_when_unhealthy = terminate_when_unhealthy
        self.exclude_root_xy_from_obs = exclude_root_xy_from_obs
        self.qvel_clip = qvel_clip
        super().__init__(
            xml_file,
            frame_skip=frame_skip,
            reset_noise_scale=reset_noise_scale,
            camera_name=camera_name,
            **kwargs,
        )

    def _setup(self) -> None:
        m = self.model
        self._root_id = self.body_id(self.root_body)
        if self.camera_name is not None and mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_CAMERA, self.camera_name) < 0:
            self.camera_name = None  # fall back to the free camera for custom models

        # qpos entries holding the root's world x/y position: hiding them makes the policy translation-invariant.
        excluded: set[int] = set()
        if self.exclude_root_xy_from_obs:
            for j in range(m.njnt):
                if m.jnt_bodyid[j] != self._root_id:
                    continue
                adr = m.jnt_qposadr[j]
                if m.jnt_type[j] == mujoco.mjtJoint.mjJNT_FREE:
                    excluded.update({adr, adr + 1})
                elif m.jnt_type[j] == mujoco.mjtJoint.mjJNT_SLIDE and abs(m.jnt_axis[j][2]) < 0.5:
                    excluded.add(adr)
        self._obs_qpos_idx = np.array([i for i in range(m.nq) if i not in excluded], dtype=int)

    # ------------------------------------------------------------------ state
    @property
    def root_pos(self) -> np.ndarray:
        return self.data.xpos[self._root_id]

    @property
    def tilt(self) -> float:
        """Angle (rad) between the root body's z-axis and world up."""
        cos_tilt = float(np.clip(self.data.xmat[self._root_id][8], -1.0, 1.0))
        return float(np.arccos(cos_tilt))

    @property
    def is_healthy(self) -> bool:
        state_ok = np.isfinite(self.data.qpos).all() and np.isfinite(self.data.qvel).all()
        lo, hi = self.healthy_z_range
        z_ok = lo < self.root_pos[2] < hi
        tilt_ok = self.max_tilt is None or self.tilt < self.max_tilt
        return bool(state_ok and z_ok and tilt_ok)

    # ------------------------------------------------------------------ task
    def _get_obs(self) -> np.ndarray:
        qvel = self.data.qvel
        if self.qvel_clip is not None:
            qvel = np.clip(qvel, -self.qvel_clip, self.qvel_clip)
        return np.concatenate([self.data.qpos[self._obs_qpos_idx], qvel]).astype(np.float64)

    def _pre_step(self) -> dict[str, Any]:
        return {"xy": self.root_pos[:2].copy()}

    def _compute_reward(self, action: np.ndarray, pre_step: dict[str, Any]) -> tuple[float, dict[str, Any]]:
        xy_vel = (self.root_pos[:2] - pre_step["xy"]) / self.dt
        healthy = self.is_healthy
        forward_reward = self.forward_reward_weight * xy_vel[0]
        healthy_reward = self.healthy_reward * float(healthy)
        ctrl_cost = self.ctrl_cost_weight * float(np.sum(np.square(action)))
        reward = forward_reward + healthy_reward - ctrl_cost
        info = {
            "x_position": float(self.root_pos[0]),
            "z_position": float(self.root_pos[2]),
            "x_velocity": float(xy_vel[0]),
            "y_velocity": float(xy_vel[1]),
            "reward_forward": float(forward_reward),
            "reward_healthy": float(healthy_reward),
            "reward_ctrl": -ctrl_cost,
        }
        return reward, info

    def _is_terminated(self) -> bool:
        return self.terminate_when_unhealthy and not self.is_healthy
