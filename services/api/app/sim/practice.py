"""Practice runs: randomised headless episodes that tune the motion planner, then a fixed validation suite.

This is parameter search over a scripted planner on CPU MuJoCo. It is real simulation with real numbers, but
it is not reinforcement learning and it produces no neural policy.
"""

from __future__ import annotations

import random
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from typing import Callable

import numpy as np

from app.contracts import Scene
from app.sim.cell import CellSim, PlannerParams
from app.sim.scene import yaw_of, quat_of

SUITE = "shelve_boxes_suite_v1"
THRESHOLDS = {"nominal": 0.9, "disturbed": 0.75}


@dataclass
class Episode:
    shelved: int
    expected: int
    sim_seconds: float
    drops: int

    @property
    def success(self) -> float:
        return self.shelved / self.expected if self.expected else 1.0

    @property
    def reward(self) -> float:
        """Items shelved per simulated minute, with a penalty for each dropped item."""
        return 60 * self.shelved / max(self.sim_seconds, 1.0) - 2.0 * self.drops - 20 * (1 - self.success)


def run_episode(scene_json: str, params: dict[str, float], seed: int, disturbed: bool) -> Episode:
    rng = random.Random(seed)
    scene = Scene.model_validate_json(scene_json)
    for o in scene.objects:
        if o.kind != "item":
            continue
        o.mass_kg = (o.mass_kg or 1.0) * rng.uniform(0.8, 1.2)
        x, y, z = o.pose.pos
        o.pose.pos = (x + rng.uniform(-0.015, 0.015), y + rng.uniform(-0.015, 0.015), z)
        o.pose.quat = quat_of(yaw_of(o.pose.quat) + rng.uniform(-0.15, 0.15))
    sim = CellSim(scene, PlannerParams(**params))
    n = len(sim.items)
    limit = 20.0 + 14.0 * n
    next_push = rng.uniform(3, 6)
    idle_since = None
    while sim.t < limit:
        sim.step()
        if disturbed and sim.t >= next_push:
            next_push = sim.t + rng.uniform(3, 6)
            roll = rng.random()
            if roll < 0.2 and sim.held is not None:
                sim.release()  # knocked off the cup mid-carry
                continue
            pool = [i for i in range(n) if i != sim.held and (sim.shelved(i) if roll > 0.8 else not sim.shelved(i))]
            if pool:
                i = rng.choice(pool)
                a, v = rng.uniform(0, 6.283), rng.uniform(0.8, 2.0)
                sim.push(sim.items[i].body, [sim.items[i].mass * v * np.cos(a), sim.items[i].mass * v * np.sin(a), 0])
        if sim.planner.phase in ("idle", "full"):
            idle_since = sim.t if idle_since is None else idle_since
            if sim.t - idle_since > 1.5:
                break
        else:
            idle_since = None
    shelved = sum(sim.shelved(i) for i in range(n))
    # Items the shelf has no room for are not failures.
    expected = shelved if sim.planner.phase == "full" else n
    return Episode(int(shelved), int(expected), sim.t, sim.planner.drops)


def _episode(args) -> Episode:
    return run_episode(*args)


def _sample(base: PlannerParams, sigma: float, rng: random.Random) -> PlannerParams:
    out = {}
    for k, (lo, hi) in PlannerParams.BOUNDS.items():
        out[k] = min(hi, max(lo, getattr(base, k) + rng.gauss(0, sigma) * (hi - lo)))
    return PlannerParams(**out)


def practise(scene: Scene, episodes: int, on_progress: Callable[[dict], None], workers: int = 6, seed: int = 0) -> tuple[PlannerParams, dict]:
    """Tunes the planner with about `episodes` practice runs, then validates. Returns (params, report)."""
    rng = random.Random(seed)
    scene_json = scene.model_dump_json(by_alias=True)
    candidates, per = 4, 2
    validation = max(8, episodes // 5)
    iterations = max(2, (episodes - 2 * validation) // (candidates * per))
    best, best_reward = PlannerParams(), None
    done = 0

    with ProcessPoolExecutor(max_workers=workers) as pool:
        for it in range(iterations):
            sigma = 0.25 * (1 - it / iterations) + 0.05
            trial = [best] + [_sample(best, sigma, rng) for _ in range(candidates - 1)]
            seeds = [rng.randrange(1 << 30) for _ in range(per)]
            jobs = [(scene_json, p.to_dict(), s, k % 2 == 1) for p in trial for k, s in enumerate(seeds)]
            results = list(pool.map(_episode, jobs))
            done += len(jobs)
            scores = [float(np.mean([e.reward for e in results[c * per : (c + 1) * per]])) for c in range(candidates)]
            top = int(np.argmax(scores))
            if best_reward is None or scores[top] > scores[0] or top == 0:
                best, best_reward = trial[top], scores[top]
            on_progress(
                {
                    "step": done,
                    "mean_reward": round(float(np.mean(scores)), 3),
                    "best_reward": round(best_reward, 3),
                    "success_rate": round(float(np.mean([e.success for e in results])), 3),
                    "params": best.to_dict(),
                    "stage": "tuning",
                }
            )

        on_progress({"step": done, "stage": "validating", "params": best.to_dict()})
        tests = []
        for test_id, disturbed in (("nominal", False), ("disturbed", True)):
            jobs = [(scene_json, best.to_dict(), 10_000 + k, disturbed) for k in range(validation)]
            res = list(pool.map(_episode, jobs))
            done += len(jobs)
            value = sum(e.shelved for e in res) / max(1, sum(e.expected for e in res))
            tests.append({"test_id": test_id, "metric": "items_shelved_rate", "value": round(value, 3), "threshold": THRESHOLDS[test_id], "pass": value >= THRESHOLDS[test_id], "episodes": len(res)})
            cycle = [e.sim_seconds / e.shelved for e in res if e.shelved]
            tests.append({"test_id": f"{test_id}_cycle_time", "metric": "seconds_per_item", "value": round(float(np.mean(cycle)), 2) if cycle else None, "threshold": None, "pass": True, "episodes": len(res)})
            tests.append({"test_id": f"{test_id}_drops", "metric": "count", "value": sum(e.drops for e in res), "threshold": None, "pass": True, "episodes": len(res)})
            on_progress({"step": done, "stage": "validating", "params": best.to_dict()})

    report = {
        "schema": "validation_report/v1",
        "suite": SUITE,
        "episodes_per_test": validation,
        "practice_episodes": done,
        "tests": tests,
        "overall_pass": all(t["pass"] for t in tests),
        "method": "Scripted motion planner tuned by random search over randomised CPU MuJoCo episodes. Not a neural policy.",
    }
    return best, report
