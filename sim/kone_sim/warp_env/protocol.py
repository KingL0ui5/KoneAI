"""Pipetting protocol on the studio arm, GPU (MuJoCo Warp): the environment page's scene and its SO-101 arm.

The arm's tool point stands in for a pipette tip. An episode is a run of transfers (source tube -> plate well): the
tip must reach each target (well / tube opening at working depth) and hold it, still, for ``hold_steps`` control steps
(aspirate / dispense), in order. Labware is virtual (positions only, no collision); its pose is privileged
information in the observation. Not sim-to-real: the policy sees exact target positions.

Robustness (domain randomisation, per episode / per step): deck (plate + tube rack) placed anywhere reachable and
rotated, a rack bumped mid-run (deck jumps a few mm), random pushes on the gripper, action noise and dropped commands,
noisy tip readings, random protocol (which tubes, which wells, how many transfers).
"""

from __future__ import annotations

import math
from typing import Any

from kone_sim.envs.pick_place import MAX_SPEED
from kone_sim.scene import TABLE_Z
from kone_sim.station import CONTROL_HZ
from kone_sim.warp_env.pick_place import PickPlaceWarpEnv

__all__ = ["ProtocolWarpEnv", "PROTO_OBS_DIM"]

PITCH = 0.009                      # 96-well pitch
PLATE_ROWS, PLATE_COLS = 8, 12
N_TUBES, TUBE_PITCH = 4, 0.020
PLATE_TOP, TUBE_TOP = 0.070, 0.095  # labware top above the table (on a riser: the gripper body must clear the table)
DEPTH = {"well": 0.006, "tube": 0.015}   # working depth below the top
TOL_XY = {"well": 0.0022, "tube": 0.0045}
TOL_Z = 0.004
MAX_TRANSFERS = 4
S = 2 * MAX_TRANSFERS               # targets per episode (tube, well, tube, well, ...)
PROTO_OBS_DIM = 3 + 3 + 3 + 3 + 3 + 3 + 3 + 1 + 1 + 1 + 1 + 2   # = 27


class ProtocolWarpEnv(PickPlaceWarpEnv):
    num_obs = PROTO_OBS_DIM
    obs_version = "protocol_obs/v1"

    def __init__(self, *args: Any, hold_steps: int = 5, push_prob: float = 0.02, push_force: float = 3.0,
                 bump_prob: float = 0.002, bump_mm: float = 4.0, obs_noise_mm: float = 0.3, act_noise: float = 0.05,
                 drop_prob: float = 0.02, deck_jitter: float = 0.04, hover: bool = False,
                 riser_range: tuple | list | None = None, tube_extra: tuple | list = (0.0, 0.05), yaw_range: float = 0.35,
                 **kw: Any) -> None:
        # hover: targets are just above the opening (top + 4 mm) instead of below it (the live scene's labware is solid)
        # riser_range: per-episode plate top height above the table [lo, hi] (tube top = plate top + tube_extra)
        self.hover, self.yaw_range = bool(hover), float(yaw_range)
        self.riser_range = tuple(riser_range) if riser_range is not None else None
        self.tube_extra = tuple(tube_extra)
        self.hold_steps, self.push_prob, self.push_force = int(hold_steps), push_prob, push_force
        self.bump_prob, self.bump_m, self.obs_noise = bump_prob, bump_mm / 1000, obs_noise_mm / 1000
        self.act_noise, self.drop_prob, self.deck_jitter = act_noise, drop_prob, deck_jitter
        self._ready = False
        super().__init__(*args, **kw)

    # ---------------------------------------------------------------- deck geometry
    def _setup(self) -> None:
        torch, dev = self._torch, self.device
        f32 = torch.float32
        r, c = torch.meshgrid(torch.arange(PLATE_ROWS, device=dev), torch.arange(PLATE_COLS, device=dev), indexing="ij")
        wells = torch.stack([(c.flatten() - 5.5) * PITCH, -(r.flatten() - 3.5) * PITCH], -1).to(f32)    # plate centre frame
        tubes = torch.stack([(torch.arange(N_TUBES, device=dev) - 1.5) * TUBE_PITCH,
                             torch.full((N_TUBES,), 0.065, device=dev)], -1).to(f32)
        self._wells, self._tubes = wells, tubes
        # Deck centres (x, y) where every well and tube is reachable at working depth, from a grid over the table.
        b = self._base.float()
        gx, gy = torch.meshgrid(torch.linspace(-0.05, 0.45, 101, device=dev), torch.linspace(-0.40, 0.40, 161, device=dev),
                                indexing="ij")
        cand = torch.stack([gx.flatten(), gy.flatten()], -1) + b[:2]
        pts = torch.cat([wells, tubes], 0)
        if self.riser_range is None:
            ok = torch.ones(len(cand), device=dev, dtype=torch.bool)
            for yaw in (-0.35, 0.0, 0.35):
                cs, sn = math.cos(yaw), math.sin(yaw)
                rot = torch.tensor([[cs, -sn], [sn, cs]], device=dev, dtype=f32)
                p = cand[:, None, :] + (pts @ rot.T)[None] - b[:2]
                for z in (TABLE_Z + PLATE_TOP - DEPTH["well"], TABLE_Z + 0.10):
                    zz = torch.full(p.shape[:2], z - float(b[2]), device=dev)
                    ok &= self._feasible(p[..., 0].double(), p[..., 1].double(), zz.double(), margin=0.08).all(1)
            if not ok.any():
                raise ValueError("no reachable deck position on this table")
            self._deck_cands = cand[ok]
            self._deck_trip = None
        else:
            # (x, y, yaw) triples, each reachable at the lowest and highest working height
            lo, hi = self.riser_range
            zs = (TABLE_Z + lo + (0.004 if self.hover else -DEPTH["well"]), TABLE_Z + hi + self.tube_extra[1] + 0.01)
            trips = []
            for k in range(-8, 9):
                yaw = self.yaw_range * k / 8
                cs, sn = math.cos(yaw), math.sin(yaw)
                rot = torch.tensor([[cs, -sn], [sn, cs]], device=dev, dtype=f32)
                p = cand[:, None, :] + (pts @ rot.T)[None] - b[:2]
                okk = torch.ones(len(cand), device=dev, dtype=torch.bool)
                for z in zs:
                    zz = torch.full(p.shape[:2], z - float(b[2]), device=dev)
                    okk &= self._feasible(p[..., 0].double(), p[..., 1].double(), zz.double(), margin=0.03).all(1)
                c = cand[okk]
                trips.append(torch.cat([c, torch.full((len(c), 1), yaw, device=dev)], -1))
            trip = torch.cat(trips, 0)
            if len(trip) == 0:
                raise ValueError("no reachable deck position on this table")
            self._deck_trip = trip
            self._deck_cands = trip[:, :2]
        N = self.num_envs
        self.deck = torch.zeros(N, 3, device=dev)            # x, y, yaw
        self.seq = torch.zeros(N, S, 3, device=dev)          # target positions (world)
        self.seq_kind = torch.zeros(N, S, device=dev, dtype=torch.bool)  # True = well
        self.seq_idx = torch.zeros(N, S, 2, device=dev, dtype=torch.long)  # (tube|well index, is_well)
        self.n_targets = torch.full((N,), S, device=dev, dtype=torch.long)
        self.k = torch.zeros(N, device=dev, dtype=torch.long)
        self.hold = torch.zeros(N, device=dev, dtype=torch.long)
        self.push = torch.zeros(N, 3, device=dev)
        self.done_count = torch.zeros(N, device=dev)
        self.plate_top = torch.full((N,), PLATE_TOP, device=dev)
        self.tube_top = torch.full((N,), TUBE_TOP, device=dev)
        self._ready = True

    def _place(self, m) -> None:
        """World positions of the targets from ``deck`` and ``seq_idx`` (envs in mask ``m``)."""
        torch = self._torch
        x, y, yaw = self.deck.unbind(-1)
        cs, sn = torch.cos(yaw), torch.sin(yaw)
        idx, is_w = self.seq_idx[..., 0], self.seq_idx[..., 1].bool()
        loc = torch.where(is_w[..., None], self._wells[idx.clamp(max=95)], self._tubes[idx.clamp(max=N_TUBES - 1)])
        wx = x[:, None] + cs[:, None] * loc[..., 0] - sn[:, None] * loc[..., 1]
        wy = y[:, None] + sn[:, None] * loc[..., 0] + cs[:, None] * loc[..., 1]
        if self.hover:
            zw, zt = TABLE_Z + self.plate_top + 0.004, TABLE_Z + self.tube_top + 0.004
        else:
            zw, zt = TABLE_Z + self.plate_top - DEPTH["well"], TABLE_Z + self.tube_top - DEPTH["tube"]
        wz = torch.where(is_w, zw[:, None].expand_as(wx), zt[:, None].expand_as(wx))
        new = torch.stack([wx, wy, wz], -1)
        self.seq = torch.where(m[:, None, None], new, self.seq)
        self.seq_kind = torch.where(m[:, None], is_w, self.seq_kind)

    def _new_protocol(self, m) -> None:
        torch, g, dev, N = self._torch, self._gen, self.device, self.num_envs
        c = self._deck_cands[torch.randint(0, len(self._deck_cands), (N,), device=dev, generator=g)]
        j = (torch.rand(N, 2, device=dev, generator=g) - 0.5) * 2 * self.deck_jitter * 0.1
        yaw = (torch.rand(N, device=dev, generator=g) - 0.5) * 2 * self.yaw_range
        if self._deck_trip is not None:
            t = self._deck_trip[torch.randint(0, len(self._deck_trip), (N,), device=dev, generator=g)]
            c = t[:, :2]
            yaw = t[:, 2] + (torch.rand(N, device=dev, generator=g) - 0.5) * (self.yaw_range / 8)
        if self.riser_range is not None:
            lo, hi = self.riser_range
            pt = lo + (hi - lo) * torch.rand(N, device=dev, generator=g)
            tt = pt + self.tube_extra[0] + (self.tube_extra[1] - self.tube_extra[0]) * torch.rand(N, device=dev, generator=g)
            self.plate_top = torch.where(m, pt, self.plate_top)
            self.tube_top = torch.where(m, tt, self.tube_top)
        self.deck = torch.where(m[:, None], torch.cat([c + j, yaw[:, None]], -1), self.deck)
        tube = torch.randint(0, N_TUBES, (N, MAX_TRANSFERS), device=dev, generator=g)
        well = torch.randint(0, 96, (N, MAX_TRANSFERS), device=dev, generator=g)
        idx = torch.stack([tube, well], -1).reshape(N, S)
        is_w = torch.tensor([0, 1] * MAX_TRANSFERS, device=dev).expand(N, S)
        self.seq_idx = torch.where(m[:, None, None], torch.stack([idx, is_w], -1), self.seq_idx)
        nt = 2 * torch.randint(1, MAX_TRANSFERS + 1, (N,), device=dev, generator=g)
        self.n_targets = torch.where(m, nt, self.n_targets)
        self.k.masked_fill_(m, 0)
        self.hold.masked_fill_(m, 0)
        self.done_count.masked_fill_(m, 0)
        self.push.masked_fill_(m[:, None], 0.0)
        self._place(m)

    # ---------------------------------------------------------------- overrides
    def _reset_where(self, mask, ids=None) -> None:
        super()._reset_where(mask, ids)
        if self._ready:
            self._new_protocol(mask)

    def _cur(self):
        ar = self._ar
        k = self.k.clamp(max=S - 1)
        return self.seq[ar, k], self.seq_kind[ar, k], self.seq[ar, (k + 1).clamp(max=S - 1)]

    def _potential(self, f: dict):
        torch = self._torch
        tgt, _, _ = self._cur()
        d = torch.linalg.norm(f["tcp"] - tgt, dim=-1)
        phi = 2.0 * self.done_count + (1 - torch.tanh(10 * d)) + 0.5 * (1 - torch.tanh(200 * d))
        return phi, d

    def _observe(self, f: dict):
        torch = self._torch
        tcp = f["tcp"]
        b = self._site_body
        cv = self.t_cvel[:, b]
        vel = cv[:, 3:] - torch.cross(tcp - self.t_com[:, self._root], cv[:, :3], dim=-1)
        noisy = tcp + torch.randn(tcp.shape, device=self.device, generator=self._gen) * self.obs_noise
        tgt, kind, nxt = self._cur()
        last = (self.k + 1 >= self.n_targets).float()[:, None]
        return torch.cat([
            noisy - self._base32, vel, (self.sp - tcp.double()).float(),
            (tgt - noisy) * 10, (tgt.double() - self.sp).float() * 10, (nxt - noisy) * (1 - last), self.push / max(self.push_force, 1e-6),
            kind.float()[:, None], (self.hold.float() / self.hold_steps)[:, None],
            (self.k.float() / S)[:, None], last,
            torch.sin(self.deck[:, 2:3]), torch.cos(self.deck[:, 2:3]),
        ], -1)

    def _apply_action(self, a) -> None:
        torch, g, N = self._torch, self._gen, self.num_envs
        a = a.to(device=self.device, dtype=torch.float64).reshape(N, -1)[:, :4].clone()
        a[:, :3] += torch.randn(N, 3, device=self.device, generator=g, dtype=a.dtype) * self.act_noise
        drop = torch.rand(N, device=self.device, generator=g) < self.drop_prob
        a[:, :3] = torch.where(drop[:, None], torch.zeros_like(a[:, :3]), a[:, :3])
        a[:, 3] = -1.0   # gripper stays open, no grasping
        super()._apply_action(a)
        # random pushes on the gripper body (a hand, a cable)
        new = torch.rand(N, device=self.device, generator=g) < self.push_prob
        f = torch.randn(N, 3, device=self.device, generator=g) * self.push_force
        self.push = torch.where(new[:, None], f, self.push * 0.85)
        self.t_xfrc[:, self._grip_body, :3] = self.push

    def step(self, actions):
        torch = self._torch
        a = torch.as_tensor(actions, device=self.device, dtype=torch.float64).reshape(self.num_envs, -1)[:, :4]
        a = torch.nan_to_num(a).clamp(-1.0, 1.0)
        self._apply_action(a)
        self._physics()
        self.episode_length_buf += 1
        f = self._frame()
        tcp = f["tcp"]
        tgt, kind, _ = self._cur()
        err = tcp - tgt
        tol = torch.where(kind, TOL_XY["well"], TOL_XY["tube"])
        b = self._site_body
        cv = self.t_cvel[:, b]
        vel = cv[:, 3:] - torch.cross(tcp - self.t_com[:, self._root], cv[:, :3], dim=-1)
        inside = (torch.linalg.norm(err[:, :2], dim=-1) < tol) & (err[:, 2].abs() < TOL_Z) & \
                 (torch.linalg.norm(vel, dim=-1) < 0.05)
        self.hold = torch.where(inside, self.hold + 1, torch.zeros_like(self.hold))
        reached = self.hold >= self.hold_steps
        self.k = self.k + reached.long()
        self.done_count = self.done_count + reached.float()
        self.hold = torch.where(reached, torch.zeros_like(self.hold), self.hold)
        success = self.k >= self.n_targets
        # rack bumped: the deck jumps a few mm (and the targets with it)
        bump = torch.rand(self.num_envs, device=self.device, generator=self._gen) < self.bump_prob
        if bool(bump.any()):
            self.deck[:, :2] += bump[:, None] * (torch.rand(self.num_envs, 2, device=self.device, generator=self._gen) - 0.5) * 2 * self.bump_m
            self._place(bump)

        phi, dist = self._potential(f)
        reward = phi - self.phi - 0.002 * a[:, :3].square().sum(-1).float() + 0.05 * inside.float() \
            + 5.0 * reached.float() + 10.0 * success.float()
        bad = ~torch.isfinite(reward) | ~torch.isfinite(self.t_qvel).all(-1)
        reward = torch.where(bad, torch.zeros_like(reward), reward)
        success = success & ~bad
        terminated = success | bad
        truncated = ~terminated & (self.episode_length_buf >= self.max_steps)
        done = terminated | truncated
        self.ep_return += reward
        frac = self.done_count / self.n_targets.float()
        stats = torch.stack([done.float().sum(), (self.ep_return * done).sum(), (self.episode_length_buf * done).float().sum(),
                             success.float().sum(), (frac * done).sum(), truncated.float().sum(), (dist * done).sum()]).tolist()
        info: dict[str, Any] = {"is_success": success, "time_outs": truncated, "distance": dist}
        n = stats[0]
        if n > 0:
            info["log"] = {"episode/return": stats[1] / n, "episode/length": stats[2] / n, "episode/success": stats[3] / n,
                           "episode/steps_done_frac": stats[4] / n, "episode/timeout": stats[5] / n,
                           "episode/final_distance": stats[6] / n, "episode/count": n}
        self._reset_where(done)
        f = self._frame()
        self.phi, _ = self._potential(f)
        obs = torch.nan_to_num(self._observe(f), nan=0.0, posinf=0.0, neginf=0.0)
        return obs, reward, terminated, truncated, info

    def reset(self, bank_ids=None):
        if not self._ready:
            self._setup()
        allm = self._torch.ones(self.num_envs, device=self.device, dtype=self._torch.bool)
        super()._reset_where(allm, None if bank_ids is None else self._torch.as_tensor(bank_ids, device=self.device))
        self._new_protocol(allm)
        f = self._frame()
        self.phi, _ = self._potential(f)
        return self._observe(f)
