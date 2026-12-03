"""Massively parallel ``PickPlaceEnv`` on the GPU: MuJoCo Warp physics, torch for actions, observations and rewards.

Sim-to-sim parity with the CPU env (``kone_sim.envs.pick_place``) is the point: a policy trained here runs unchanged
through the CPU ``observe`` / ``apply_action`` in the live sim. So this module is a batched port of exactly those
functions, on the same compiled model (``scene_model``), with the same constants and env kwargs:

- actions: setpoint integration, leash to the tool point, layout / height clamps, ``StationSim._reach_clip`` (all
  ``_CLIP_SCALES`` at once), analytic IK (``arm_ik``) clipped to ``_Q_LO`` / ``_Q_HI``, grasp assist on the
  open -> close transition (a per-world weld pose in ``eq_data``, as ``StationSim._attach``), opening lets go;
- observation (34 dims, same order and units), potential-based reward, success / failure / truncation;
- resets: drawn from a bank of initial states made on the CPU by ``PickPlaceEnv.reset`` itself (``build_reset_bank``,
  cached on disk), so the reset distribution is the CPU env's. A bank entry holds the full state after the CPU
  reset's ``mj_forward`` (positions, velocities, solver warm start, item masses and the kinematic quantities the
  observation reads), so the first observation and action of an episode see what the CPU env sees.

Like the CPU env (and ``mj_step``), observations read the kinematics computed at the start of the last physics
substep. All per-step work stays on the GPU; the 10 physics substeps of one 50 Hz step are one CUDA graph.
One small device -> host copy per step builds ``info["log"]`` (the episode statistics).

v1 supports the built-in SO-101 arm only (``scene_supported``): Menagerie arms use the numerical IK in
``StationSim._ik_menagerie``, which is not ported.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any

import mujoco
import numpy as np

from kone_sim.envs.pick_place import (ACT_DIM, DEMO_BRIEF, FLOOR_T, GRASP_XY, GRASP_Z, MAX_SPEED, OBS_DIM, REST_SPEED,
                                      SP_LEASH, Z_MAX, Z_MIN, PickPlaceEnv, observe)
from kone_sim.scene import (DEFAULT_ROBOT, JOINT_RANGE, LAYOUT_HI, LAYOUT_LO, SHOULDER_H, TABLE_Z, TOOL_LEN,
                            brief_to_scene, mjcf_sha256, robot_model)
from kone_sim.station import _CLIP_SCALES, _Q_HI, _Q_LO, CLOSED, CONTROL_HZ, OPEN

__all__ = ["PickPlaceWarpEnv", "scene_supported", "build_reset_bank", "load_bank_state", "BANK_VERSION"]

BANK_VERSION = "pick_place_bank/v1"
BANK_FIELDS = ("qpos", "qvel", "qacc_warmstart", "ctrl", "xpos", "xquat", "site_xpos", "cvel", "subtree_com",
               "body_mass", "body_inertia", "sp", "target")
# PickPlaceEnv kwargs that shape the reset distribution (the bank depends on these, and on the scene).
RESET_KWARGS = ("randomize", "settle_s", "prepack_prob", "start_jitter", "mass_jitter", "carton_shift_prob")
REWARD_KWARGS = ("success_bonus", "fail_penalty", "action_cost")
RENDER_KWARGS = ("render_mode", "width", "height")


def _load_scene(scene: dict | None, scene_file: str | None) -> dict:
    if scene is None and scene_file:
        scene = json.loads(Path(scene_file).read_text())
    if scene is None:
        scene = brief_to_scene(DEMO_BRIEF, scene_id="pick_place_demo")
    return copy.deepcopy(scene)


def scene_supported(scene: dict | None) -> tuple[bool, str]:
    """Can this scene be trained on the GPU env? v1: the built-in SO-101 arm, with items and a shipping carton."""
    if scene is None:
        return True, "demo scene"
    try:
        arm = robot_model(scene)
    except (KeyError, TypeError) as e:
        return False, f"scene has no robot ({e})"
    if arm != DEFAULT_ROBOT:
        return False, f"GPU training supports the built-in {DEFAULT_ROBOT} arm only, not {arm}"
    objs = scene.get("objects", [])
    if not any(o.get("asset_id", "").startswith("item_") for o in objs):
        return False, "the scene has no items to pick"
    if not any(o.get("asset_id", "").startswith("shipping_carton") for o in objs):
        return False, "the scene has no shipping carton"
    return True, "ok"


# ---------------------------------------------------------------------------------------------- reset bank (CPU)
def _snapshot(env: PickPlaceEnv) -> dict[str, np.ndarray]:
    sim, d, m = env.sim, env.sim.data, env.sim.model
    return {"qpos": d.qpos.copy(), "qvel": d.qvel.copy(), "qacc_warmstart": d.qacc_warmstart.copy(), "ctrl": d.ctrl.copy(),
            "xpos": d.xpos.copy(), "xquat": d.xquat.copy(), "site_xpos": d.site_xpos.copy(), "cvel": d.cvel.copy(),
            "subtree_com": d.subtree_com.copy(), "body_mass": m.body_mass.copy(), "body_inertia": m.body_inertia.copy(),
            "sp": np.asarray(sim.sp, dtype=float).copy(), "target": np.int64(list(sim.items).index(env.target))}


def _bank_chunk(scene: dict, reset_kw: dict, seeds: list[int]) -> dict[str, np.ndarray]:
    """Initial states from ``PickPlaceEnv.reset(seed=s)``, one per seed (a seed whose reset finds nothing to pick
    is skipped)."""
    env = PickPlaceEnv(scene=scene, **reset_kw)
    rows = []
    for s in seeds:
        try:
            env.reset(seed=int(s))
        except RuntimeError:
            continue
        rows.append(_snapshot(env))
    env.close()
    return {k: np.stack([r[k] for r in rows]) for k in BANK_FIELDS} if rows else {}


def _bank_path(scene: dict, reset_kw: dict, size: int, seed: int) -> Path:
    key = json.dumps({"v": BANK_VERSION, "mjcf": mjcf_sha256(scene), "items": [o["instance_id"] for o in scene["objects"]],
                      "kw": reset_kw, "size": size, "seed": seed}, sort_keys=True)
    root = Path(os.environ.get("KONE_RESET_BANK_DIR") or Path.home() / ".cache" / "kone_sim" / "reset_banks")
    return root / f"{hashlib.sha256(key.encode()).hexdigest()[:24]}.npz"


def build_reset_bank(scene: dict, size: int = 8192, seed: int = 0, workers: int | None = None, cache: bool = True,
                     **reset_kw) -> dict[str, np.ndarray]:
    """``size`` initial states drawn by the CPU env's own reset (``PickPlaceEnv(scene, **reset_kw).reset``), across
    ``workers`` processes (default: cores - 2, at most 16; 0 = in this process). Cached on disk, keyed by the
    compiled scene, the reset kwargs, size and seed (``KONE_RESET_BANK_DIR``, default ~/.cache/kone_sim/reset_banks)."""
    reset_kw = {k: reset_kw[k] for k in RESET_KWARGS if k in reset_kw}
    path = _bank_path(scene, reset_kw, size, seed)
    if cache and path.is_file():
        with np.load(path) as f:
            return {k: f[k] for k in BANK_FIELDS}
    seeds = [int(x) for x in np.random.SeedSequence(seed).generate_state(size + size // 8 + 8, dtype=np.uint32)]
    if workers is None:
        workers = max(1, min(16, (os.cpu_count() or 2) - 2, size // 256))
    if workers <= 1:
        parts = [_bank_chunk(scene, reset_kw, seeds)]
    else:
        import multiprocessing as mp
        from concurrent.futures import ProcessPoolExecutor

        chunks = [seeds[i::workers] for i in range(workers)]
        with ProcessPoolExecutor(workers, mp_context=mp.get_context("spawn")) as ex:
            parts = list(ex.map(_bank_chunk, [scene] * workers, [reset_kw] * workers, chunks))
    parts = [p for p in parts if p]
    bank = {k: np.concatenate([p[k] for p in parts])[:size] for k in BANK_FIELDS}
    if len(bank["target"]) < size // 2:
        raise RuntimeError("the CPU env could not reset this scene (no reachable item at rest to pick)")
    if cache:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp.npz")
        np.savez(tmp, **bank)
        os.replace(tmp, path)
    return bank


def load_bank_state(env: PickPlaceEnv, bank: dict[str, np.ndarray], i: int) -> np.ndarray:
    """Put a CPU ``PickPlaceEnv`` in bank state ``i`` (as if its ``reset`` had drawn it); returns the observation."""
    sim, m, d = env.sim, env.sim.model, env.sim.data
    mujoco.mj_setState(m, d, env._state0, env._state_spec)
    d.qpos[:], d.qvel[:], d.qacc_warmstart[:], d.ctrl[:] = bank["qpos"][i], bank["qvel"][i], bank["qacc_warmstart"][i], bank["ctrl"][i]
    d.eq_active[:] = 0
    d.xfrc_applied[:] = 0
    m.body_mass[:], m.body_inertia[:] = bank["body_mass"][i], bank["body_inertia"][i]
    sim.held, sim.grip, sim.target, sim.skip, sim.pushes = None, OPEN, None, {}, []
    sim.sp = np.array(bank["sp"][i], dtype=float)
    d.time = 0.0
    mujoco.mj_forward(m, d)
    env.target = list(sim.items)[int(bank["target"][i])]
    env._steps = 0
    env._phi, _ = env._potential()
    return observe(sim, env.target)


# ---------------------------------------------------------------------------------------------- GPU env
class PickPlaceWarpEnv:
    """``num_envs`` copies of ``PickPlaceEnv`` stepping together on one GPU. Batched torch API (rsl_rl style):
    ``reset() -> obs [N, 34]``, ``step(actions [N, 4]) -> obs, reward, terminated, truncated, info``; finished envs are
    reset inside ``step`` (their returned obs is the first of the next episode)."""

    num_obs = OBS_DIM
    num_actions = ACT_DIM

    def __init__(self, scene: dict | None = None, num_envs: int = 1024, device: str = "cuda:0", max_steps: int = 300,
                 seed: int = 0, bank_size: int | None = None, scene_file: str | None = None, bank_workers: int | None = None,
                 nconmax: int | None = None, njmax: int | None = None, **env_kwargs: Any) -> None:
        import torch
        import warp as wp
        import mujoco_warp as mjw

        self._torch, self._wp, self._mjw = torch, wp, mjw
        scene = _load_scene(scene, scene_file)
        ok, why = scene_supported(scene)
        if not ok:
            raise ValueError(why)
        unknown = set(env_kwargs) - set(RESET_KWARGS) - set(REWARD_KWARGS) - set(RENDER_KWARGS)
        if unknown:
            raise TypeError(f"unknown env kwargs: {sorted(unknown)}")
        self.scene = scene
        self.num_envs = int(num_envs)
        self.device = str(device)
        self.max_episode_length = self.max_steps = int(max_steps)
        self.seed = int(seed)
        cpu_kw = {k: v for k, v in env_kwargs.items() if k not in ("render_mode",)}
        self.cpu = PickPlaceEnv(scene=scene, max_steps=max_steps, **cpu_kw)  # indices, constants, rendering
        cpu, sim, m = self.cpu, self.cpu.sim, self.cpu.sim.model
        self.success_bonus, self.fail_penalty, self.action_cost = cpu.success_bonus, cpu.fail_penalty, cpu.action_cost
        reset_kw = {k: getattr(cpu, k) for k in RESET_KWARGS}
        self.bank_np = build_reset_bank(scene, size=int(bank_size or 8192), seed=self.seed, workers=bank_workers, **reset_kw)

        wp.init()
        self._wp_device = wp.get_device(self.device)
        torch.cuda.set_device(torch.device(self.device))
        dev = self.device
        N = self.num_envs
        f32, f64 = torch.float32, torch.float64
        self._gen = torch.Generator(device=dev)
        self._gen.manual_seed(self.seed)

        # ---- model, per-world fields, data
        names = list(sim.items)
        K = len(names)
        nconmax = int(nconmax or 96 + 32 * K)
        njmax = int(njmax or 6 * nconmax + 64)
        with wp.ScopedDevice(self._wp_device):
            self.wm = mjw.put_model(m)
            self.wd = mjw.put_data(m, sim.data, nworld=N, nconmax=nconmax, njmax=njmax)
            wm = self.wm
            wm.eq_data = wp.from_torch(wp.to_torch(wm.eq_data).repeat(N, 1, 1).contiguous(), dtype=wm.eq_data.dtype)
            wm.body_mass = wp.from_torch(wp.to_torch(wm.body_mass).repeat(N, 1).contiguous(), dtype=wm.body_mass.dtype)
            wm.body_inertia = wp.from_torch(wp.to_torch(wm.body_inertia).repeat(N, 1, 1).contiguous(), dtype=wm.body_inertia.dtype)
        T = wp.to_torch
        wd = self.wd
        self.t_qpos, self.t_qvel, self.t_warm, self.t_ctrl = T(wd.qpos), T(wd.qvel), T(wd.qacc_warmstart), T(wd.ctrl)
        self.t_xpos, self.t_xquat, self.t_site = T(wd.xpos), T(wd.xquat), T(wd.site_xpos)
        self.t_cvel, self.t_com, self.t_eq_active = T(wd.cvel), T(wd.subtree_com), T(wd.eq_active)
        self.t_xfrc, self.t_qfrc, self.t_time = T(wd.xfrc_applied), T(wd.qfrc_applied), T(wd.time)
        self.t_eq_data, self.t_mass, self.t_inertia = T(self.wm.eq_data), T(self.wm.body_mass), T(self.wm.body_inertia)

        # ---- constants (indices into the model, sizes)
        self._site = int(sim.site)
        self._grip_body = int(sim.grip_body)
        self._root = int(m.body_rootid[m.site_bodyid[sim.site]])
        self._site_body = int(m.site_bodyid[sim.site])
        self._item_body = torch.tensor([sim.items[n]["body"] for n in names], device=dev)
        self._item_vadr = torch.tensor([int(sim.items[n]["vadr"]) for n in names], device=dev)
        self._item_eq = torch.tensor([sim.items[n]["eq"] for n in names], device=dev)
        self._item_h = torch.tensor([float(sim.items[n]["h"]) for n in names], device=dev, dtype=f32)
        self._item_size = torch.tensor([[float(x) for x in sim.items[n]["size"]] for n in names], device=dev, dtype=f32)
        self._zone_body = int(cpu.zone["body"])
        self._zone_size = torch.tensor(cpu.zone["size"], device=dev, dtype=f32)
        self._base = torch.tensor(sim.base, device=dev, dtype=f64)
        self._base32 = self._base.float()
        self._l1, self._l2 = float(sim.l1), float(sim.l2)
        self._q_lo = torch.tensor(_Q_LO, device=dev, dtype=f64)
        self._q_hi = torch.tensor(_Q_HI, device=dev, dtype=f64)
        self._jr = torch.tensor(list(JOINT_RANGE.values())[:4], device=dev, dtype=f64)
        self._scales = torch.tensor(_CLIP_SCALES, device=dev, dtype=f64)
        self._lay_lo = torch.tensor([LAYOUT_LO[0], LAYOUT_LO[1], Z_MIN], device=dev, dtype=f64)
        self._lay_hi = torch.tensor([LAYOUT_HI[0], LAYOUT_HI[1], Z_MAX], device=dev, dtype=f64)
        self._ar = torch.arange(N, device=dev)
        self._substeps = int(round(1 / (CONTROL_HZ * m.opt.timestep)))

        # ---- reset bank on the GPU
        self.bank_size = len(self.bank_np["target"])
        self.bank = {k: torch.as_tensor(v, device=dev, dtype=torch.long if k == "target" else (f64 if k == "sp" else f32))
                     for k, v in self.bank_np.items()}

        # ---- per-env state
        self.sp = torch.zeros(N, 3, device=dev, dtype=f64)
        self.closed = torch.zeros(N, device=dev, dtype=torch.bool)
        self.held = torch.zeros(N, device=dev, dtype=torch.bool)
        self.target = torch.zeros(N, device=dev, dtype=torch.long)
        self.episode_length_buf = torch.zeros(N, device=dev, dtype=torch.long)
        self.phi = torch.zeros(N, device=dev, dtype=f32)
        self.ep_return = torch.zeros(N, device=dev, dtype=f32)

        # ---- CUDA graph of one control step's physics (kernels are compiled by a first, uncaptured step)
        with wp.ScopedDevice(self._wp_device):
            self._stream = wp.get_stream(self._wp_device)
            mjw.step(self.wm, wd)
            wp.synchronize_device(self._wp_device)
            with wp.ScopedCapture(device=self._wp_device, stream=self._stream) as cap:
                for _ in range(self._substeps):
                    mjw.step(self.wm, wd)
            self._graph = cap.graph
        self.reset()

    # ------------------------------------------------------------------ helpers
    def _physics(self) -> None:
        wp = self._wp
        caller = wp.stream_from_torch(self._torch.cuda.current_stream(self.device))
        self._stream.wait_stream(caller)
        wp.capture_launch(self._graph, stream=self._stream)
        caller.wait_stream(self._stream)

    @staticmethod
    def _quat_conj(q):
        return q * q.new_tensor([1.0, -1.0, -1.0, -1.0])

    def _quat_mul(self, a, b):
        aw, av, bw, bv = a[..., :1], a[..., 1:], b[..., :1], b[..., 1:]
        w = aw * bw - (av * bv).sum(-1, keepdim=True)
        v = aw * bv + bw * av + self._torch.cross(av, bv, dim=-1)
        return self._torch.cat([w, v], -1)

    def _rot(self, v, q):
        """Rotate vector ``v`` by unit quaternion ``q`` (mju_rotVecQuat)."""
        w, u = q[..., :1], q[..., 1:]
        t = 2 * self._torch.cross(u, v, dim=-1)
        return v + w * t + self._torch.cross(u, t, dim=-1)

    def _arm_ik(self, x, y, z):
        """``scene.arm_ik`` on tensors (base frame): shoulder_pan, shoulder_lift, elbow_flex, wrist_flex."""
        torch, l1, l2 = self._torch, self._l1, self._l2
        r, wz = torch.hypot(x, y), z + TOOL_LEN - SHOULDER_H
        d = torch.hypot(r, wz)
        dmax = l1 + l2 - 0.004
        s = torch.where(d > dmax, dmax / d, torch.ones_like(d))
        r, wz, d = r * s, wz * s, torch.minimum(d, torch.full_like(d, dmax))
        d = d.clamp_min(abs(l1 - l2) + 0.01)
        alpha = torch.atan2(wz, r) + torch.acos(((l1 * l1 + d * d - l2 * l2) / (2 * l1 * d)).clamp(-1.0, 1.0))
        beta = torch.atan2(wz - l1 * torch.sin(alpha), r - l1 * torch.cos(alpha))
        q1, phi = math.pi / 2 - alpha, -beta
        return torch.stack([torch.atan2(y, x), q1, phi - q1, math.pi / 2 - phi], -1)

    def _feasible(self, x, y, z, margin: float = 0.05):
        """``scene.arm_feasible`` on tensors."""
        torch = self._torch
        inside = torch.hypot(torch.hypot(x, y), z + TOOL_LEN - SHOULDER_H) <= self._l1 + self._l2 - 0.012
        q = self._arm_ik(x, y, z)
        ok = ((q > self._jr[:, 0] + margin) & (q < self._jr[:, 1] - margin)).all(-1)
        return inside & ok

    def _reach_clip(self, p):
        """``StationSim._reach_clip`` for the built-in arm: first feasible radial scale in ``_CLIP_SCALES`` order."""
        torch = self._torch
        d = p[:, :2] - self._base[:2]
        xy = d[:, None, :] * self._scales[None, :, None]  # relative to the base
        z = (p[:, 2] - self._base[2])[:, None].expand(-1, len(self._scales))
        feas = self._feasible(xy[..., 0], xy[..., 1], z)
        first = torch.argmax(feas.to(torch.uint8), dim=1)
        q = torch.cat([self._base[:2] + xy[self._ar, first], p[:, 2:]], -1)
        return torch.where(feas.any(1)[:, None], q, p)

    def _ik(self, sp, grip):
        rel = sp - self._base
        q = self._arm_ik(rel[:, 0], rel[:, 1], rel[:, 2])
        q = self._torch.cat([q, self._torch.zeros_like(q[:, :1]), grip[:, None]], -1)
        return self._torch.minimum(self._torch.maximum(q, self._q_lo), self._q_hi)

    # ------------------------------------------------------------------ geometry shared by obs and reward
    def _frame(self) -> dict:
        """Everything the observation and the reward read from the current physics state."""
        torch, ar = self._torch, self._ar
        xpos = self.t_xpos
        tb = self._item_body[self.target]
        ip = xpos[ar, tb]  # [N, 3]
        h = self._item_h[self.target]
        zp = xpos[:, self._zone_body]
        sx, sy, wall = self._zone_size
        all_ip = xpos[:, self._item_body]  # [N, K, 3]
        dz = all_ip - zp[:, None, :]
        geo_in = (dz[..., 0].abs() < sx / 2) & (dz[..., 1].abs() < sy / 2) & (dz[..., 2] > -0.01) & (dz[..., 2] < wall + 0.12)
        K = all_ip.shape[1]
        is_t = torch.nn.functional.one_hot(self.target, K).bool()
        others = geo_in & ~is_t  # only the target can be held
        floor = zp[:, 2] + FLOOR_T
        tops = torch.where(others, all_ip[..., 2] + self._item_h / 2, torch.full_like(all_ip[..., 2], -1e9))
        fill = torch.maximum(floor, tops.max(1).values)
        in_zone = geo_in[ar, self.target] & ~self.held
        return {"tcp": self.t_site[:, self._site], "ip": ip, "h": h, "zp": zp, "fill": fill, "in_zone": in_zone,
                "floor": floor}

    def _potential(self, f: dict):
        torch = self._torch
        tcp, ip, h, zp, fill = f["tcp"], f["ip"], f["h"], f["zp"], f["fill"]
        sx, sy, wall = self._zone_size
        # not held
        top = ip.clone()
        top[:, 2] += h / 2
        dist_reach = torch.linalg.norm(tcp - top, dim=-1)
        phi_free = torch.where(f["in_zone"], torch.full_like(dist_reach, 6.0), 1 - torch.tanh(10 * dist_reach))
        dist_free = torch.where(f["in_zone"], torch.zeros_like(dist_reach), dist_reach)
        # held
        bottom = ip[:, 2] - h / 2
        dxy = torch.linalg.norm(ip[:, :2] - zp[:, :2], dim=-1)
        inside = ((ip[:, 0] - zp[:, 0]).abs() < sx / 2 - 0.01) & ((ip[:, 1] - zp[:, 1]).abs() < sy / 2 - 0.01)
        clear_z = torch.maximum(zp[:, 2] + wall, fill) + 0.01
        clearance = torch.where(inside, torch.ones_like(dxy), ((bottom - clear_z) / 0.03).clamp(0.0, 1.0))
        above = (bottom - fill).clamp_min(0.0)
        phi_held = 2.0 + 1.5 * (1 - torch.tanh(5 * dxy)) + 0.5 * clearance + (1 - torch.tanh(10 * above)) * inside.float()
        dist_held = torch.hypot(dxy, above)
        return torch.where(self.held, phi_held, phi_free), torch.where(self.held, dist_held, dist_free)

    def _observe(self, f: dict):
        torch, ar = self._torch, self._ar
        tcp, ip, h, zp, fill = f["tcp"], f["ip"], f["h"], f["zp"], f["fill"]
        b = self._site_body
        cv = self.t_cvel[:, b]
        vel = cv[:, 3:] - torch.cross(tcp - self.t_com[:, self._root], cv[:, :3], dim=-1)  # mj_objectVelocity, world frame
        top = ip.clone()
        top[:, 2] += h / 2
        bottom = ip.clone()
        bottom[:, 2] -= h / 2
        place = torch.stack([zp[:, 0], zp[:, 1], fill], -1)
        q = self.t_xquat[ar, self._item_body[self.target]]
        w, x, y, z = q.unbind(-1)
        yaw = torch.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
        iv = self.t_qvel[ar[:, None], self._item_vadr[self.target][:, None] + torch.arange(3, device=self.device)]
        one = torch.ones_like(fill)
        obs = torch.cat([
            tcp - self._base32, vel, (self.sp - tcp.double()).float(),
            torch.where(self.closed, one, -one)[:, None], self.held.float()[:, None],
            top - tcp, self._item_size[self.target], torch.sin(yaw)[:, None], torch.cos(yaw)[:, None], iv,
            place - tcp, place - bottom, self._zone_size.expand(len(fill), 3),
            (bottom[:, 2] - TABLE_Z)[:, None], f["in_zone"].float()[:, None], (fill - f["floor"])[:, None],
        ], -1)
        return obs

    # ------------------------------------------------------------------ actions
    def _apply_action(self, a) -> None:
        torch, ar = self._torch, self._ar
        a = a.to(device=self.device, dtype=torch.float64).reshape(self.num_envs, -1)[:, :ACT_DIM]
        a = torch.nan_to_num(a).clamp(-1.0, 1.0)
        tcp = self.t_site[:, self._site].double()
        sp = self.sp + a[:, :3] * (MAX_SPEED / CONTROL_HZ)
        lead = sp - tcp
        n = torch.linalg.norm(lead, dim=-1, keepdim=True)
        sp = torch.where(n > SP_LEASH, tcp + lead * (SP_LEASH / n.clamp_min(1e-12)), sp)
        sp = torch.minimum(torch.maximum(sp, self._lay_lo), self._lay_hi)
        self.sp = self._reach_clip(sp)

        close = a[:, 3] > 0
        tb = self._item_body[self.target]
        ip, iq = self.t_xpos[ar, tb].double(), self.t_xquat[ar, tb].double()
        top = ip[:, 2] + self._item_h[self.target].double() / 2
        near = (torch.linalg.norm(tcp[:, :2] - ip[:, :2], dim=-1) < GRASP_XY) & ((tcp[:, 2] - top).abs() < GRASP_Z)
        attach = close & ~self.closed & ~self.held & near
        detach = ~close & self.held
        eq = self._item_eq[self.target]
        gp, gq = self.t_xpos[:, self._grip_body].double(), self.t_xquat[:, self._grip_body].double()
        neg = self._quat_conj(gq)
        rel_p = self._rot(ip - gp, neg)
        rel_q = self._quat_mul(neg, iq)
        row = self.t_eq_data[ar, eq]
        new = torch.cat([torch.zeros_like(rel_p), rel_p, rel_q, torch.ones_like(rel_p[:, :1]), row[:, 11:].double()], -1).float()
        self.t_eq_data[ar, eq] = torch.where(attach[:, None], new, row)
        act = self.t_eq_active[ar, eq]
        self.t_eq_active[ar, eq] = (act | attach) & ~detach
        self.held = (self.held | attach) & ~detach
        self.closed = close
        grip = torch.where(close, torch.full_like(a[:, 0], CLOSED), torch.full_like(a[:, 0], OPEN))
        self.t_ctrl[:] = self._ik(self.sp, grip).float()

    # ------------------------------------------------------------------ resets
    def _reset_where(self, mask, ids=None) -> None:
        """Start a new episode in the envs where ``mask``: a random bank state, or ``ids`` (bank indices, all envs)."""
        torch = self._torch
        if ids is None:
            ids = torch.randint(0, self.bank_size, (self.num_envs,), device=self.device, generator=self._gen)
        B, m = self.bank, mask
        for dst, key in ((self.t_qpos, "qpos"), (self.t_qvel, "qvel"), (self.t_warm, "qacc_warmstart"), (self.t_ctrl, "ctrl"),
                         (self.t_xpos, "xpos"), (self.t_xquat, "xquat"), (self.t_site, "site_xpos"), (self.t_cvel, "cvel"),
                         (self.t_com, "subtree_com"), (self.t_mass, "body_mass"), (self.t_inertia, "body_inertia")):
            src = B[key][ids]
            dst.copy_(torch.where(m.view(-1, *([1] * (dst.dim() - 1))), src, dst))
        self.t_eq_active.masked_fill_(m[:, None], False)
        self.t_xfrc.zero_()
        self.t_qfrc.zero_()
        self.t_time.masked_fill_(m, 0.0)
        self.sp = torch.where(m[:, None], B["sp"][ids], self.sp)
        self.target = torch.where(m, B["target"][ids], self.target)
        self.closed &= ~m
        self.held &= ~m
        self.episode_length_buf.masked_fill_(m, 0)
        self.ep_return.masked_fill_(m, 0.0)

    def reset(self, bank_ids=None):
        """Reset every env (to random bank states, or to ``bank_ids`` [N]); returns obs [N, 34]."""
        torch = self._torch
        allm = torch.ones(self.num_envs, device=self.device, dtype=torch.bool)
        if bank_ids is not None:
            bank_ids = torch.as_tensor(bank_ids, device=self.device, dtype=torch.long).reshape(self.num_envs)
        self._reset_where(allm, bank_ids)
        f = self._frame()
        self.phi, _ = self._potential(f)
        return self._observe(f)

    # ------------------------------------------------------------------ step
    def step(self, actions):
        torch = self._torch
        a = torch.as_tensor(actions, device=self.device, dtype=torch.float64).reshape(self.num_envs, -1)[:, :ACT_DIM]
        a = torch.nan_to_num(a).clamp(-1.0, 1.0)
        self._apply_action(a)
        self._physics()
        self.episode_length_buf += 1
        f = self._frame()
        phi, dist = self._potential(f)
        reward = phi - self.phi - self.action_cost * a[:, :3].square().sum(-1).float()
        ar = self._ar
        iv = self.t_qvel[ar[:, None], self._item_vadr[self.target][:, None] + torch.arange(3, device=self.device)]
        success = ~self.held & f["in_zone"] & (torch.linalg.norm(iv, dim=-1) < REST_SPEED)
        failed = (f["ip"][:, 2] < TABLE_Z - 0.05) | (f["zp"][:, 2] < TABLE_Z - 0.05)
        reward = reward + torch.where(success, self.success_bonus, torch.where(failed, -self.fail_penalty, 0.0))
        # A world whose physics blew up (contact buffer overflow, NaN) ends now with zero reward and is reset.
        bad = ~torch.isfinite(reward) | ~torch.isfinite(self.t_qvel).all(-1)
        reward = torch.where(bad, torch.zeros_like(reward), reward)
        success, failed = success & ~bad, failed & ~bad
        terminated = success | failed | bad
        truncated = ~terminated & (self.episode_length_buf >= self.max_steps)
        done = terminated | truncated
        self.ep_return += reward
        stats = torch.stack([done.float().sum(), (self.ep_return * done).sum(), (self.episode_length_buf * done).float().sum(),
                             success.float().sum(), (failed & ~success).float().sum(), truncated.float().sum(),
                             (dist * done).sum()]).tolist()  # the one host sync per step
        info: dict[str, Any] = {"is_success": success, "time_outs": truncated, "distance": dist}
        n = stats[0]
        if n > 0:
            info["log"] = {"episode/return": stats[1] / n, "episode/length": stats[2] / n, "episode/success": stats[3] / n,
                           "episode/failed": stats[4] / n, "episode/timeout": stats[5] / n, "episode/final_distance": stats[6] / n,
                           "episode/count": n}
        self._reset_where(done)
        f = self._frame()
        self.phi, _ = self._potential(f)
        obs = torch.nan_to_num(self._observe(f), nan=0.0, posinf=0.0, neginf=0.0)
        return obs, reward, terminated, truncated, info

    # ------------------------------------------------------------------ inspection
    def to_cpu(self, env_id: int = 0) -> None:
        """Copy world ``env_id`` into the helper CPU env (``self.cpu``): state, masses, grasp, setpoint, target."""
        wp_world = int(env_id)
        cpu, sim = self.cpu, self.cpu.sim
        m, d = sim.model, sim.data
        d.qpos[:] = self.t_qpos[wp_world].double().cpu().numpy()
        d.qvel[:] = self.t_qvel[wp_world].double().cpu().numpy()
        m.body_mass[:] = self.t_mass[wp_world].double().cpu().numpy()
        m.body_inertia[:] = self.t_inertia[wp_world].double().cpu().numpy()
        m.eq_data[:] = self.t_eq_data[wp_world].double().cpu().numpy()
        d.eq_active[:] = self.t_eq_active[wp_world].cpu().numpy()
        names = list(sim.items)
        cpu.target = names[int(self.target[wp_world])]
        sim.held = cpu.target if bool(self.held[wp_world]) else None
        sim.grip = CLOSED if bool(self.closed[wp_world]) else OPEN
        sim.sp = self.sp[wp_world].cpu().numpy().copy()
        mujoco.mj_forward(m, d)

    def render(self, env_id: int = 0) -> np.ndarray | None:
        """RGB frame of one world (copied into a CPU MjData), from the CPU env's camera."""
        self.to_cpu(env_id)
        self.cpu.render_mode = "rgb_array"
        return self.cpu.render()

    def overflowed(self) -> bool:
        """True if any world ran out of contact / constraint slots (raise ``nconmax`` / ``njmax``)."""
        ov = getattr(self.wd, "overflow", None)
        return bool(self._wp.to_torch(ov).any()) if ov is not None else False

    def close(self) -> None:
        self.cpu.close()
        self._graph = None
