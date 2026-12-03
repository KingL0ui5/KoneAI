"""MuJoCo RL training templates.

Importing this package registers the Gymnasium environments below:

    KoneHopper-v0       planar hopper, run forward
    KoneQuadruped-v0    4-legged walker, run forward
    KoneHumanoid-v0     biped, run forward
    KoneArmReach-v0     4-DoF arm, reach a random target
    KoneLocomotion-v0   any MJCF with a "torso" root; pass xml_file=...
    KoneReach-v0        any arm MJCF with fingertip site + mocap target; pass xml_file=...
    KonePickPlace-v0    pick an item and place it in the zone, on a customer's station scene; pass scene_file=...
"""

import os

# Headless machines (CI, GPU workers) need EGL for offscreen rendering. Must be set before mujoco is imported.
if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
    os.environ.setdefault("MUJOCO_GL", "egl")

import gymnasium as gym  # noqa: E402

from kone_sim.envs import LocomotionEnv, PickPlaceEnv, ReachEnv  # noqa: E402

__all__ = ["LocomotionEnv", "PickPlaceEnv", "ReachEnv", "ENV_IDS"]

_LOCOMOTION = "kone_sim.envs.locomotion:LocomotionEnv"
_REACH = "kone_sim.envs.reach:ReachEnv"
_PICK_PLACE = "kone_sim.envs.pick_place:PickPlaceEnv"

_REGISTRY: dict[str, dict] = {
    "KoneHopper-v0": dict(
        entry_point=_LOCOMOTION,
        max_episode_steps=1000,
        kwargs=dict(xml_file="hopper.xml", frame_skip=4, healthy_z_range=(0.7, float("inf")), max_tilt=0.2,
                    reset_noise_scale=5e-3),
    ),
    "KoneQuadruped-v0": dict(
        entry_point=_LOCOMOTION,
        max_episode_steps=1000,
        kwargs=dict(xml_file="quadruped.xml", frame_skip=5, healthy_z_range=(0.2, 1.0), ctrl_cost_weight=0.05,
                    reset_noise_scale=0.1),
    ),
    "KoneHumanoid-v0": dict(
        entry_point=_LOCOMOTION,
        max_episode_steps=1000,
        kwargs=dict(xml_file="humanoid.xml", frame_skip=5, healthy_z_range=(1.0, 2.0), forward_reward_weight=1.25,
                    healthy_reward=5.0, ctrl_cost_weight=0.1, reset_noise_scale=1e-2),
    ),
    "KoneArmReach-v0": dict(entry_point=_REACH, max_episode_steps=200, kwargs=dict(xml_file="arm.xml")),
    "KoneLocomotion-v0": dict(entry_point=_LOCOMOTION, max_episode_steps=1000),
    "KoneReach-v0": dict(entry_point=_REACH, max_episode_steps=200),
    # No TimeLimit wrapper: the env truncates itself at its max_steps kwarg.
    "KonePickPlace-v0": dict(entry_point=_PICK_PLACE),
}

ENV_IDS = tuple(_REGISTRY)

for _env_id, _spec in _REGISTRY.items():
    if _env_id not in gym.registry:
        gym.register(id=_env_id, **_spec)
