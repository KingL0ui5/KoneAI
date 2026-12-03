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
};

/** Charts shown on the Practice screen. The first two are the headline numbers. */
export const TAGS: { tag: string; title: string; hint: string; better: "up" | "down" | "none" }[] = [
  { tag: "rollout/ep_rew_mean", title: "Mean episode reward", hint: "Average score per attempt", better: "up" },
  { tag: "rollout/success_rate", title: "Success rate", hint: "Share of attempts that finish the task", better: "up" },
  { tag: "rollout/ep_len_mean", title: "Episode length", hint: "Simulation steps per attempt", better: "down" },
  { tag: "eval/mean_reward", title: "Evaluation reward", hint: "Score with exploration switched off", better: "up" },
  { tag: "train/value_loss", title: "Value loss", hint: "Error of the reward prediction", better: "down" },
  { tag: "train/approx_kl", title: "Policy change", hint: "How far each update moves the policy", better: "none" },
];

/** Base URL of a TensorBoard instance to link to, if one is configured. */
export const TENSORBOARD_URL: string | null = (import.meta.env.PUBLIC_TENSORBOARD_URL as string | undefined) ?? null;

const UPDATES = 60;
const INTERVAL_MS = 400;
const TOTAL_STEPS = 2_000_000;

/** Deterministic noise in [-1, 1) seeded from a string (FNV-1a hash into mulberry32). */
function noise(seed: string): () => number {
  let a = 2166136261;
  for (let i = 0; i < seed.length; i++) a = Math.imul(a ^ seed.charCodeAt(i), 16777619);
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return (((t ^ (t >>> 14)) >>> 0) / 4294967296) * 2 - 1;
  };
}

/** Synthetic curve shapes over training progress p in (0, 1], with n = noise in [-1, 1). */
const SHAPES: Record<string, (p: number, n: number) => number> = {
  "rollout/ep_rew_mean": (p, n) => -40 + 130 * (1 - Math.exp(-4 * p)) + 8 * n,
  "rollout/success_rate": (p, n) => Math.min(1, Math.max(0, 0.94 / (1 + Math.exp(-11 * (p - 0.35))) + 0.04 * n)),
  "rollout/ep_len_mean": (p, n) => 200 - 110 * (1 - Math.exp(-3.5 * p)) + 6 * n,
  "eval/mean_reward": (p, n) => -32 + 128 * (1 - Math.exp(-4 * p)) + 4 * n,
  "train/value_loss": (p, n) => Math.abs(0.04 + 0.9 * Math.exp(-5 * p) + 0.03 * n),
  "train/approx_kl": (p, n) => Math.abs(0.004 + 0.012 * Math.exp(-3 * p) + 0.002 * n),
};

/**
 * Starts training for a scene and reports progress. Returns a function that stops the updates.
 *
 * PLACEHOLDER: no training runs. This replays synthetic curves (seeded from `sceneId`, so reloads look
 * the same) over about 25 seconds and marks them `placeholder: true`.
 *
 * To integrate real training, replace the body: ask the backend to start a run for `sceneId`, then on
 * an interval fetch, for each tag in TAGS, the TensorBoard scalars endpoint (or the backend's proxy of
 * it) `/data/plugin/scalars/scalars?run=<run>&tag=<tag>`, which already returns `ScalarPoint[]`, and
 * call `onUpdate` with the same shape and `placeholder: false`. `step` is the last step of
 * `rollout/ep_rew_mean`, `total_steps` is the config's `total_timesteps`; set `status: "done"` and
 * clear the interval when the run ends. Nothing else in the UI needs to change.
 */
export function startTraining(sceneId: string, onUpdate: (run: TrainingRun) => void): () => void {
  const rand = noise(sceneId);
  const t0 = Date.now() / 1000;
  const series = TAGS.map(({ tag }) =>
    Array.from({ length: UPDATES }, (_, i): ScalarPoint => {
      const p = (i + 1) / UPDATES;
      return [t0 + (i * INTERVAL_MS) / 1000, Math.round(p * TOTAL_STEPS), SHAPES[tag](p, rand())];
    }),
  );
  let i = 0;
  const emit = () => {
    const done = i >= UPDATES;
    onUpdate({
      run: `PPO_${sceneId}`,
      status: done ? "done" : "running",
      step: Math.round((i / UPDATES) * TOTAL_STEPS),
      total_steps: TOTAL_STEPS,
      scalars: Object.fromEntries(TAGS.map(({ tag }, k) => [tag, series[k].slice(0, i)])),
      placeholder: true,
    });
    if (done) clearInterval(timer);
    i++;
  };
  const timer = setInterval(emit, INTERVAL_MS);
  emit();
  return () => clearInterval(timer);
}

/** TensorBoard-style smoothing: exponential moving average with debiasing of the zero start. */
export function smooth(points: ScalarPoint[], weight = 0.6): number[] {
  let last = 0;
  return points.map(([, , v], i) => {
    last = last * weight + (1 - weight) * v;
    return last / (1 - weight ** (i + 1));
  });
}
