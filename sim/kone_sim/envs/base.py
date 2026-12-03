"""Base Gymnasium environment around a raw MuJoCo model.

Subclasses implement ``_get_obs``, ``_compute_reward`` and ``_is_terminated`` and
may override ``_setup`` (called once after the model is loaded) and
``_reset_task`` (called on every reset, after the state has been randomized).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import gymnasium as gym
import mujoco
import numpy as np
from gymnasium import spaces

TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "templates"
ASSETS_DIR = Path(__file__).resolve().parents[2] / "assets"


def resolve_xml(xml_file: str | Path) -> Path:
    """Resolve an MJCF path: absolute, relative to CWD, or a file in templates/ or assets/."""
    path = Path(xml_file)
    candidates = [path, TEMPLATES_DIR / path, ASSETS_DIR / path]
    if path.suffix == "":
        candidates += [TEMPLATES_DIR / f"{path}.xml", ASSETS_DIR / f"{path}.xml"]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(f"MJCF file not found: {xml_file} (looked in CWD, {TEMPLATES_DIR}, {ASSETS_DIR})")


class MujocoTemplateEnv(gym.Env):
    """Loads an MJCF file and exposes a normalized [-1, 1] action space."""

    metadata = {"render_modes": ["human", "rgb_array"], "render_fps": 50}

    def __init__(
        self,
        xml_file: str | Path,
        frame_skip: int = 4,
        reset_noise_scale: float = 0.0,
        render_mode: str | None = None,
        width: int = 640,
        height: int = 480,
        camera_name: str | None = None,
    ) -> None:
        self.xml_path = resolve_xml(xml_file)
        self.model = mujoco.MjModel.from_xml_path(str(self.xml_path))
        self.data = mujoco.MjData(self.model)
        if self.model.nu == 0:
            raise ValueError(f"{self.xml_path.name} has no actuators; nothing for a policy to control.")

        self.frame_skip = int(frame_skip)
        self.reset_noise_scale = float(reset_noise_scale)
        self.init_qpos = self.data.qpos.copy()
        self.init_qvel = self.data.qvel.copy()

        # Policy acts in [-1, 1]; rescale to each actuator's ctrlrange (or [-1, 1] if unlimited).
        limited = self.model.actuator_ctrllimited.astype(bool)
        ctrlrange = np.where(limited[:, None], self.model.actuator_ctrlrange, [-1.0, 1.0])
        self._ctrl_low, self._ctrl_high = ctrlrange[:, 0].copy(), ctrlrange[:, 1].copy()
        self.action_space = spaces.Box(-1.0, 1.0, shape=(self.model.nu,), dtype=np.float32)

        self.metadata = {**self.metadata, "render_fps": int(round(1.0 / self.dt))}
        if render_mode is not None and render_mode not in self.metadata["render_modes"]:
            raise ValueError(f"Unsupported render_mode {render_mode!r}")
        self.render_mode = render_mode
        self.width, self.height = width, height
        self.camera_name = camera_name
        self._renderer: mujoco.Renderer | None = None
        self._viewer = None

        self._setup()
        mujoco.mj_forward(self.model, self.data)
        obs = self._get_obs()
        self.observation_space = spaces.Box(-np.inf, np.inf, shape=obs.shape, dtype=np.float64)

    # ------------------------------------------------------------------ hooks
    def _setup(self) -> None:
        """Look up ids/indices once after the model is loaded."""

    def _reset_task(self) -> None:
        """Randomize task-specific state (targets, terrain, ...) on reset."""

    def _get_obs(self) -> np.ndarray:
        raise NotImplementedError

    def _compute_reward(self, action: np.ndarray, pre_step: dict[str, Any]) -> tuple[float, dict[str, Any]]:
        raise NotImplementedError

    def _is_terminated(self) -> bool:
        return False

    def _pre_step(self) -> dict[str, Any]:
        """Capture anything needed for the reward before the physics advances."""
        return {}

    # ------------------------------------------------------------------ gym API
    @property
    def dt(self) -> float:
        return float(self.model.opt.timestep) * self.frame_skip

    def reset(self, *, seed: int | None = None, options: dict[str, Any] | None = None):
        super().reset(seed=seed)
        mujoco.mj_resetData(self.model, self.data)
        s = self.reset_noise_scale
        self.data.qpos[:] = self.init_qpos + self.np_random.uniform(-s, s, size=self.model.nq)
        self.data.qvel[:] = self.init_qvel + s * self.np_random.standard_normal(self.model.nv)
        self._reset_task()
        mujoco.mj_forward(self.model, self.data)
        if self.render_mode == "human":
            self.render()
        return self._get_obs(), {}

    def step(self, action):
        action = np.clip(np.asarray(action, dtype=np.float64), -1.0, 1.0)
        self.data.ctrl[:] = self._ctrl_low + 0.5 * (action + 1.0) * (self._ctrl_high - self._ctrl_low)
        pre = self._pre_step()
        mujoco.mj_step(self.model, self.data, nstep=self.frame_skip)
        reward, info = self._compute_reward(action, pre)
        terminated = self._is_terminated()
        if self.render_mode == "human":
            self.render()
        return self._get_obs(), float(reward), bool(terminated), False, info

    def render(self):
        if self.render_mode == "rgb_array":
            if self._renderer is None:
                self._renderer = mujoco.Renderer(self.model, height=self.height, width=self.width)
            camera = self.camera_name if self.camera_name is not None else -1
            self._renderer.update_scene(self.data, camera=camera)
            return self._renderer.render()
        if self.render_mode == "human":
            if self._viewer is None:
                from mujoco import viewer as mj_viewer  # lazy: needs a display

                self._viewer = mj_viewer.launch_passive(self.model, self.data)
                if self.camera_name is not None:
                    self._viewer.cam.type = mujoco.mjtCamera.mjCAMERA_FIXED
                    self._viewer.cam.fixedcamid = mujoco.mj_name2id(
                        self.model, mujoco.mjtObj.mjOBJ_CAMERA, self.camera_name
                    )
            if self._viewer.is_running():
                self._viewer.sync()
        return None

    def close(self) -> None:
        if self._renderer is not None:
            self._renderer.close()
            self._renderer = None
        if self._viewer is not None:
            self._viewer.close()
            self._viewer = None

    # ------------------------------------------------------------------ utils
    def body_id(self, name: str) -> int:
        idx = mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_BODY, name)
        if idx < 0:
            raise KeyError(f"Body {name!r} not found in {self.xml_path.name}")
        return idx

    def site_id(self, name: str) -> int:
        idx = mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_SITE, name)
        if idx < 0:
            raise KeyError(f"Site {name!r} not found in {self.xml_path.name}")
        return idx
