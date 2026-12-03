"""A tiny torch env with PickPlaceWarpEnv's interface (for train_gpu tests without MuJoCo Warp).

Move a point to a goal: obs 34 (point, goal, goal - point, zeros), action 4 (dx, dy, dz, unused), potential-based
reward, success (terminated) within 5 cm, truncated after max_steps. Auto-resets done envs inside step().
"""

from __future__ import annotations

import torch


class FakePickPlaceEnv:
    num_obs = 34
    num_actions = 4

    def __init__(self, scene: dict | None = None, num_envs: int = 64, device: str = "cpu", max_steps: int = 50,
                 seed: int = 0, **_):
        self.num_envs, self.device, self.max_episode_length = int(num_envs), device, int(max_steps)
        self.gen = torch.Generator(device=device).manual_seed(seed)
        self.p = torch.zeros(num_envs, 3, device=device)
        self.goal = torch.zeros(num_envs, 3, device=device)
        self.t = torch.zeros(num_envs, dtype=torch.long, device=device)
        self.obs_buf = torch.zeros(num_envs, 34, device=device)

    def _reset_idx(self, mask: torch.Tensor) -> None:
        n = self.num_envs
        self.p = torch.where(mask[:, None], torch.rand(n, 3, generator=self.gen, device=self.device) - 0.5, self.p)
        self.goal = torch.where(mask[:, None], torch.rand(n, 3, generator=self.gen, device=self.device) - 0.5,
                                self.goal)
        self.t = torch.where(mask, 0, self.t)

    def _obs(self) -> torch.Tensor:
        self.obs_buf[:, 0:3] = self.p  # in place, like a GPU env reusing its buffer
        self.obs_buf[:, 3:6] = self.goal
        self.obs_buf[:, 6:9] = self.goal - self.p
        return self.obs_buf

    def reset(self) -> torch.Tensor:
        self._reset_idx(torch.ones(self.num_envs, dtype=torch.bool, device=self.device))
        return self._obs()

    def step(self, actions: torch.Tensor):
        a = actions.clamp(-1, 1)
        d0 = (self.goal - self.p).norm(dim=-1)
        self.p = self.p + 0.05 * a[:, :3]
        d1 = (self.goal - self.p).norm(dim=-1)
        self.t += 1
        success = d1 < 0.05
        reward = 10.0 * (d0 - d1) + 1.0 * success.float() - 0.001 * (a ** 2).sum(-1)
        terminated = success
        truncated = (self.t >= self.max_episode_length) & ~terminated
        done = terminated | truncated
        info: dict = {"is_success": success.clone()}
        if bool(done.any()):
            info["log"] = {"episode/success": success[done].float().mean()}
        self._reset_idx(done)
        return self._obs(), reward, terminated, truncated, info

    def close(self) -> None:
        pass
