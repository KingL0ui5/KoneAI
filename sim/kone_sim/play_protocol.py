"""Video of the pipetting-protocol task (``ProtocolWarpEnv``): a trained policy or the setpoint oracle.

    uv run python -m kone_sim.play_protocol --policy runs/protocol_local/policy.pt --out protocol.mp4
    uv run python -m kone_sim.play_protocol --policy oracle --out oracle.mp4 --episodes 2

World 0 is copied to the CPU each frame and rendered with ``mujoco.Renderer``; the virtual labware (plate on a riser,
wells, tubes) and the targets are drawn as extra geoms. 50 Hz control, every 2nd step rendered -> 25 fps.
"""

from __future__ import annotations

import argparse
import json
import math

import mujoco
import numpy as np

from kone_sim.scene import TABLE_Z
from kone_sim.warp_env.protocol import DEPTH, PLATE_TOP, TOL_XY, TUBE_TOP, ProtocolWarpEnv


def _add(scn, typ, size, pos, rgba, mat=None):
    if scn.ngeom >= scn.maxgeom:
        return
    g = scn.geoms[scn.ngeom]
    mujoco.mjv_initGeom(g, int(typ), np.asarray(size, float), np.asarray(pos, float),
                        np.eye(3).flatten() if mat is None else np.asarray(mat, float).flatten(), np.asarray(rgba, np.float32))
    scn.ngeom += 1


def _draw(scn, env) -> None:
    x, y, yaw = (float(v) for v in env.deck[0].cpu())
    cs, sn = math.cos(yaw), math.sin(yaw)
    rot = np.array([[cs, -sn, 0], [sn, cs, 0], [0, 0, 1]])

    def w(p):
        return np.array([x + cs * p[0] - sn * p[1], y + sn * p[0] + cs * p[1]])

    B, C, S, Y = mujoco.mjtGeom.mjGEOM_BOX, mujoco.mjtGeom.mjGEOM_CYLINDER, mujoco.mjtGeom.mjGEOM_SPHERE, mujoco.mjtGeom.mjGEOM_CAPSULE
    # plate on its riser
    c = w((0.0, 0.0))
    _add(scn, B, [0.064, 0.043, PLATE_TOP / 2], [c[0], c[1], TABLE_Z + PLATE_TOP / 2], [0.95, 0.96, 0.96, 1], rot)
    for p in env._wells.cpu().numpy():
        q = w(p)
        _add(scn, C, [0.0027, 0.0006, 0], [q[0], q[1], TABLE_Z + PLATE_TOP + 0.0002], [0.25, 0.35, 0.38, 1], rot)
    # tube rack on its riser, tubes
    tubes = env._tubes.cpu().numpy()
    c = w((0.0, float(tubes[0, 1])))
    _add(scn, B, [0.05, 0.014, (TUBE_TOP - 0.03) / 2], [c[0], c[1], TABLE_Z + (TUBE_TOP - 0.03) / 2], [0.85, 0.9, 0.92, 1], rot)
    for p in tubes:
        q = w(p)
        _add(scn, C, [0.005, 0.02, 0], [q[0], q[1], TABLE_Z + TUBE_TOP - 0.02], [0.75, 0.85, 1.0, 0.55], rot)
    # targets: done (blue), current (green well / orange tube), upcoming (faint)
    k, n = int(env.k[0]), int(env.n_targets[0])
    seq, kind = env.seq[0].cpu().numpy(), env.seq_kind[0].cpu().numpy()
    for i in range(n):
        p = seq[i]
        if i < k:
            _add(scn, S, [0.003, 0, 0], p + [0, 0, 0.006], [0.2, 0.45, 1.0, 1])
        elif i == k:
            col = [0.1, 0.85, 0.35, 0.9] if kind[i] else [1.0, 0.55, 0.1, 0.9]
            _add(scn, S, [0.004, 0, 0], p, col)
            tol = TOL_XY["well"] if kind[i] else TOL_XY["tube"]
            _add(scn, C, [tol, 0.0005, 0], p, col[:3] + [0.35])
        else:
            _add(scn, S, [0.0025, 0, 0], p + [0, 0, 0.004], [0.9, 0.9, 0.3, 0.6])


def _overlay(frame: np.ndarray, text: str) -> np.ndarray:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return frame
    im = Image.fromarray(frame)
    d = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", max(16, frame.shape[0] // 28))
    except OSError:
        font = ImageFont.load_default()
    d.rectangle([0, 0, frame.shape[1], frame.shape[0] // 14 + 8], fill=(255, 255, 255))
    d.text((14, 6), text, fill=(10, 40, 45), font=font)
    return np.asarray(im)


def protocol_frames(policy_path: str = "oracle", episodes: int = 3, seed: int = 0, width: int = 1280, height: int = 720,
                    env_kwargs: dict | None = None, max_steps: int = 400, device: str | None = None,
                    show_packing: bool = False, stats: dict | None = None):
    """Yield RGB frames (25 fps: every 2nd 50 Hz step) of ``episodes`` protocol episodes driven by ``policy_path``
    (TorchScript policy.pt) or the scripted oracle. ``stats`` (if given) gets ``frames`` and ``completed``."""
    import torch

    env_kwargs = {"hold_steps": 3} if env_kwargs is None else env_kwargs
    dev = device or ("cuda:0" if torch.cuda.is_available() else "cpu")
    env = ProtocolWarpEnv(num_envs=1, device=dev, max_steps=max_steps, seed=seed, bank_size=64, **env_kwargs)
    pol = None if policy_path == "oracle" else torch.jit.load(policy_path, map_location=dev).eval()

    m = env.cpu.sim.model
    m.vis.global_.offwidth, m.vis.global_.offheight = max(m.vis.global_.offwidth, width), max(m.vis.global_.offheight, height)
    if not show_packing:  # hide the packing-station fixtures (tote, carton, items) so the deck reads clearly
        items = {int(v["body"]) for v in env.cpu.sim.items.values()}
        for gi in range(m.ngeom):
            rn = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, int(m.body_rootid[m.geom_bodyid[gi]])) or ""
            if any(k in rn for k in ("tote", "carton", "item")) or int(m.geom_bodyid[gi]) in items:
                m.geom_rgba[gi, 3] = 0.0
    r = mujoco.Renderer(m, height=height, width=width)
    cam = mujoco.MjvCamera()
    cam.type = mujoco.mjtCamera.mjCAMERA_FREE
    cam.distance, cam.elevation = 0.85, -35.0
    stats = stats if stats is not None else {}
    stats.update(frames=0, completed=0)
    obs = env.reset()
    ep, step = 0, 0
    try:
        while ep < episodes:
            tgt, kind, _ = env._cur()
            if pol is None:
                act = torch.zeros(1, 4, device=dev)
                act[:, :3] = ((tgt - env.sp.float()) / 0.01).clamp(-1, 1)
            else:
                with torch.no_grad():
                    act = pol(obs.float())
            if step % 2 == 0:
                env.to_cpu(0)
                dx, dy = float(env.deck[0, 0]), float(env.deck[0, 1])
                base = env._base32.cpu().numpy()
                cam.lookat[:] = [(dx + base[0]) / 2, (dy + base[1]) / 2, TABLE_Z + 0.06]
                cam.azimuth = math.degrees(math.atan2(dy - base[1], dx - base[0])) + 180 + 35
                r.update_scene(env.cpu.sim.data, camera=cam)
                _draw(r.scene, env)
                tcp = env.t_site[0, env._site]
                err = float(torch.linalg.norm(tcp[:2] - tgt[0, :2])) * 1000
                k, n = int(env.k[0]), int(env.n_targets[0])
                what = "dispense into well" if bool(kind[0]) else "aspirate from tube"
                who = "scripted oracle" if pol is None else "learned policy"
                txt = f"{who} | transfer {min(k // 2 + 1, n // 2)}/{n // 2} | {what} | tip error {err:.1f} mm | episode {ep + 1}"
                stats["frames"] += 1
                yield _overlay(r.render(), txt)
            obs, _, term, trunc, info = env.step(act)
            step += 1
            if bool(term[0] | trunc[0]):
                stats["completed"] += int(info["is_success"][0])
                ep += 1
                step = 0
    finally:
        r.close()
        env.close()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy", default="oracle", help="policy.pt (TorchScript) or 'oracle'")
    ap.add_argument("--out", default="protocol.mp4")
    ap.add_argument("--episodes", type=int, default=3)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--max-steps", type=int, default=400)
    ap.add_argument("--device", default=None)
    ap.add_argument("--show-packing", action="store_true", help="also draw the tote, carton and items")
    ap.add_argument("--env-kwargs", default='{"hold_steps": 3}', help="JSON env kwargs, e.g. '{\"hold_steps\": 3}'")
    a = ap.parse_args(argv)

    import imageio.v2 as imageio

    out = imageio.get_writer(a.out, fps=25, codec="libx264", quality=8, macro_block_size=8)
    st: dict = {}
    for frame in protocol_frames(a.policy, a.episodes, a.seed, a.width, a.height, json.loads(a.env_kwargs), a.max_steps,
                                 a.device, a.show_packing, st):
        out.append_data(frame)
    n_frames, succ = st["frames"], st["completed"]
    out.close()
    print(f"wrote {a.out}: {n_frames} frames, {a.episodes} episodes, {succ} completed protocols")


if __name__ == "__main__":
    main()
