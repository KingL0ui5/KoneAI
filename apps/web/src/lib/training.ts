import { api, trainingUrls, type TrainingRun as BackendRun } from "@/lib/api";

/**
 * Training metrics: the single integration point between the Practice screen and RL training.
 *
 * The training code (sim/kone_sim/train.py) is Stable-Baselines3 PPO with an EvalCallback, logging to
 * runs/<env_id>/<run>/tb. The tags below are the ones that code writes.
 */

/**
 * One scalar sample, exactly as TensorBoard's HTTP API returns it:
 * `GET <tensorboard>/data/plugin/scalars/scalars?run=<run>&tag=<tag>` responds with an array of
 * `[wall_time, step, value]` (wall_time in seconds since the epoch).
 */
export type ScalarPoint = [wall_time: number, step: number, value: number];

/** Series keyed by TensorBoard tag. */
export type Scalars = Record<string, ScalarPoint[]>;

export type TrainingRun = {
  run: string;
  status: "idle" | "running" | "done";
  step: number;
  total_steps: number;
  scalars: Scalars;
  /** True while the data is synthetic (no training backend connected). */
  placeholder: boolean;
  /** Backend run status: starting (GPU machine being prepared) | queued | running | done | failed | stopped. */
  phase?: string;
  error?: string | null;
  /** Full TensorBoard for this run (proxied by the backend). */
  tensorboard_url?: string | null;
  /** Set while a finished run is being replayed: when that run was made. Its real curves are shown again, sped up. */
  replay_of?: string;
};

/** Charts shown on the Practice screen. The first two are the headline numbers. */
export const TAGS: { tag: string; title: string; hint: string; better: "up" | "down" | "none" }[] = [
  { tag: "rollout/ep_rew_mean", title: "Mean episode reward", hint: "Average score per attempt", better: "up" },
  { tag: "eval/success_rate", title: "Success rate", hint: "Share of test attempts that place the item", better: "up" },
  { tag: "rollout/ep_len_mean", title: "Episode length", hint: "Simulation steps per attempt", better: "down" },
  { tag: "eval/mean_reward", title: "Evaluation reward", hint: "Score with exploration switched off", better: "up" },
  { tag: "train/value_loss", title: "Value loss", hint: "Error of the reward prediction", better: "down" },
  { tag: "train/approx_kl", title: "Policy change", hint: "How far each update moves the policy", better: "none" },
];

/** Base URL of a TensorBoard instance to link to, if one is configured. */
export const TENSORBOARD_URL: string | null = (import.meta.env.PUBLIC_TENSORBOARD_URL as string | undefined) ?? null;

const POLL_MS = 5000;
const ACTIVE = new Set(["starting", "queued", "running"]);

/**
 * Starts a practice run for a scene on the GPU worker, or follows the one already running for it. The run practises
 * pick-and-place in the customer's own scene with the saved layout (the backend's default preset, "pick_place_gpu"). Reports
 * progress every 5 s from the backend: run status (`/api/training/<run>`) and the curves the trainer logged
 * (`/api/training/<run>/scalars`). Returns a function that stops the updates; with `true` it also stops the run on
 * the worker (it keeps what it learned). Leaving the page only stops the updates: the run goes on.
 */
export function startTraining(sceneId: string, onUpdate: (run: TrainingRun) => void): (stopRun?: boolean) => void {
  let stopped = false;
  let runId: string | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const scalars: Scalars = {};
  let lastStep = -1;

  const report = (rec: BackendRun) => {
    const p = rec.progress;
    const total = p?.total_timesteps ?? rec.total_timesteps ?? 0;
    const step = p?.timesteps ?? 0;
    onUpdate({
      run: rec.run_id,
      status: ACTIVE.has(rec.status) ? "running" : "done",
      step,
      total_steps: Math.max(total, step, 1),
      scalars: { ...scalars },
      placeholder: false,
      phase: rec.status,
      error: rec.error ?? null,
      tensorboard_url: trainingUrls(rec.run_id).tensorboard,
    });
  };

  const poll = async () => {
    if (stopped || !runId) return;
    try {
      const rec = await api.training(runId);
      const fresh = rec.status === "starting" ? { series: {} } : await api.trainingScalars(runId, lastStep >= 0 ? lastStep : undefined);
      const now = Date.now() / 1000;
      for (const [tag, points] of Object.entries(fresh.series)) {
        const list = (scalars[tag] ??= []);
        for (const [step, value] of points) list.push([now, step, value]);
        if (list.length > 500) list.splice(0, list.length - 500);
        lastStep = Math.max(lastStep, ...points.map(([step]) => step));
      }
      if (stopped) return;
      report(rec);
      // keep polling while active, and until the results are copied home (the last curve points land then)
      if (ACTIVE.has(rec.status) || !rec.local_dir) timer = setTimeout(poll, POLL_MS);
    } catch {
      if (!stopped) timer = setTimeout(poll, POLL_MS); // backend or GPU machine busy: try again
    }
  };

  (async () => {
    try {
      const runs = await api.trainings(sceneId);
      const active = runs.find((r) => ACTIVE.has(r.status));
      const rec = active ?? (await api.startTraining(sceneId));
      if (stopped) {
        if (!active) await api.stopTraining(rec.run_id).catch(() => undefined);
        return;
      }
      runId = rec.run_id;
      report(rec);
      timer = setTimeout(poll, 1000);
    } catch (e) {
      if (!stopped)
        onUpdate({ run: "", status: "idle", step: 0, total_steps: 1, scalars: {}, placeholder: false, phase: "failed", error: e instanceof Error ? e.message : String(e), tensorboard_url: null });
    }
  })();

  return (stopRun = false) => {
    stopped = true;
    clearTimeout(timer);
    if (stopRun && runId) void api.stopTraining(runId).catch(() => undefined); // SIGINT: the worker saves what it learned
  };
}

/**
 * Demo mode: replays a finished practice run instead of starting a new one, in `seconds`. The curves and the final
 * numbers are the ones that run logged; only the pace is different. Prefers a finished run of this scene, then the
 * latest finished protocol run. Returns null when there is nothing to replay.
 */
export async function replayTraining(sceneId: string, onUpdate: (run: TrainingRun) => void, seconds = 10): Promise<(() => void) | null> {
  const done = (r: BackendRun) => r.status === "done" && !!r.local_dir;
  const runs = await api.allTrainings();
  const rec = runs.find((r) => done(r) && r.scene_id === sceneId) ?? runs.find((r) => done(r) && r.preset === "protocol_gpu") ?? runs.find(done);
  if (!rec) return null;
  const { series } = await api.trainingScalars(rec.run_id);
  const total = rec.progress?.timesteps ?? rec.total_timesteps ?? 1;
  const t0 = Date.now();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const tick = () => {
    const f = Math.min(1, (Date.now() - t0) / (seconds * 1000));
    const scalars: Scalars = {};
    for (const { tag } of TAGS) scalars[tag] = (series[tag] ?? []).filter(([step]) => step <= f * total).map(([step, value]) => [t0 / 1000, step, value]);
    onUpdate({ run: rec.run_id, status: f < 1 ? "running" : "done", step: Math.round(f * total), total_steps: total, scalars, placeholder: false,
      phase: f < 1 ? "running" : "done", error: null, tensorboard_url: null, replay_of: rec.created_at });
    if (f < 1) timer = setTimeout(tick, 200);
  };
  tick();
  return () => clearTimeout(timer);
}

/** TensorBoard-style smoothing: exponential moving average with debiasing of the zero start. */
export function smooth(points: ScalarPoint[], weight = 0.6): number[] {
  let last = 0;
  return points.map(([, , v], i) => {
    last = last * weight + (1 - weight) * v;
    return last / (1 - weight ** (i + 1));
  });
}
