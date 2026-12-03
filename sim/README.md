# kone-sim: MuJoCo RL training templates

Gymnasium environments built directly on MuJoCo 4.1 MJCF models, plus a PPO training/evaluation pipeline
(Stable-Baselines3). Everything runs in this folder's own `uv` virtual environment.

```
sim/
├── templates/          MJCF robot models (hopper, quadruped, humanoid, arm)
├── assets/             drop your own MJCF files here
├── configs/            training configs (one per template + custom.yaml)
├── kone_sim/
│   ├── envs/base.py        MujocoTemplateEnv: loads any MJCF, [-1, 1] actions, rendering
│   ├── envs/locomotion.py  LocomotionEnv: "move forward without falling", any legged model
│   ├── envs/reach.py       ReachEnv: move a fingertip site to a random mocap target
│   ├── config.py           YAML config + --set overrides
│   ├── train.py            `kone-train`
│   └── evaluate.py         `kone-eval`
└── tests/
```

## Setup

```bash
cd sim
uv sync            # creates sim/.venv with Python 3.12, mujoco, gymnasium, SB3, torch
uv run pytest      # ~10 s, includes a train -> eval smoke test
```

## Environments

| ID                  | Model            | obs / act | Task |
|---------------------|------------------|-----------|------|
| `KoneHopper-v0`     | `hopper.xml`     | 11 / 3    | hop forward, terminate if torso z < 0.7 or tilt > 0.2 rad |
| `KoneQuadruped-v0`  | `quadruped.xml`  | 27 / 8    | walk forward, terminate if torso z outside (0.2, 1.0) |
| `KoneHumanoid-v0`   | `humanoid.xml`   | 49 / 19   | run forward, terminate if torso z outside (1.0, 2.0) |
| `KoneArmReach-v0`   | `arm.xml`        | 21 / 4    | reach a random 3D target (200-step episodes) |
| `KoneLocomotion-v0` | any (`xml_file=`) | -        | generic locomotion task for your own model |
| `KoneReach-v0`      | any (`xml_file=`) | -        | generic reaching task for your own arm |

```python
import gymnasium as gym
import kone_sim  # registers the envs

env = gym.make("KoneQuadruped-v0", render_mode="rgb_array")
obs, info = env.reset(seed=0)
obs, reward, terminated, truncated, info = env.step(env.action_space.sample())
```

Every constructor argument of `LocomotionEnv` / `ReachEnv` (reward weights, `healthy_z_range`, `max_tilt`,
`frame_skip`, `reset_noise_scale`, ...) can be passed to `gym.make` or set under `env_kwargs:` in a config.

## Training

```bash
uv run kone-train --config configs/hopper.yaml
uv run kone-train --config configs/quadruped.yaml --n-envs 16 --seed 1
uv run kone-train --config configs/humanoid.yaml --set ppo.learning_rate=5e-5 --set env_kwargs.ctrl_cost_weight=0.05
uv run tensorboard --logdir runs
```

Each run writes `runs/<env_id>/<timestamp>_s<seed>/` with `config.yaml`, `final_model.zip`, `vecnormalize.pkl`,
`best/` (best by periodic evaluation), `checkpoints/` and `tb/`. Ctrl-C saves the current policy before exiting.

Reference timings on a 22-core laptop: arm reach (500k steps) ~3 min, hopper (1M) ~6 min.
PPO with small MLPs is CPU-bound by the simulation, so `device: cpu` is the default; set `--device cuda` for
large networks.

## Evaluation

```bash
uv run kone-eval runs/KoneHopper-v0/<run>                        # returns over 5 episodes
uv run kone-eval runs/KoneHopper-v0/<run> --model best --render human
uv run kone-eval runs/KoneHopper-v0/<run> --video videos/hopper.mp4
```

## Adding your own robot

1. Put `my_robot.xml` in `sim/assets/` (preview it with `uv run python -m mujoco.viewer --mjcf=assets/my_robot.xml`).
2. Follow the contract the env expects:
   - **Locomotion**: a root body named `torso` (or set `root_body`) with a free joint or planar slide/hinge
     joints, and actuators with `ctrlrange="-1 1"` (the policy's [-1, 1] output is mapped onto each actuator's
     `ctrlrange`; scale torque with `gear`). Add a `trackcom` camera named `track` for nicer videos.
   - **Reach**: a `fingertip` site, a `mocap="true"` body named `target` and a body marking the workspace centre
     (`shoulder` by default).
3. Copy `configs/custom.yaml`, set `xml_file` and tune `healthy_z_range` to your robot's standing height.
4. `uv run kone-train --config configs/my_robot.yaml`

For a new task (different reward/observations), subclass `MujocoTemplateEnv` and implement `_get_obs`,
`_compute_reward`, `_is_terminated` (and optionally `_setup`, `_reset_task`, `_pre_step`), then register it in
`kone_sim/__init__.py`.

## Notes

- Robot geoms use `contype=1 conaffinity=0`, so they collide with the floor but not with each other. Enable
  self-collision per model if your task needs it.
- On headless machines `MUJOCO_GL=egl` is set automatically for offscreen rendering.
- If a ROS 2 setup is sourced, its packages sit on `PYTHONPATH` ahead of the venv. The pytest config disables
  ROS's pytest plugins. If anything else conflicts, run with `PYTHONPATH= uv run ...`.
