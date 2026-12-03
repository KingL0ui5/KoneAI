/** Typed client for the Python backend. The browser talks to nothing else (no keys live in the website). */

export const API_URL: string = (import.meta.env.PUBLIC_API_URL as string | undefined) ?? "http://localhost:8000";

export type Item = {
  item_id: string;
  shape: "box" | "cylinder";
  size_m: [number, number, number];
  mass_kg: number;
  mass_estimated: boolean;
  accepted: boolean;
  reject_reason?: string;
};
export type Brief = { schema: string; floor_area_m2: number; aisles: number; shelf_rows_per_aisle: number; items: Item[]; assumptions: string[]; source: string };
export type Scenery = { floor_size_m: [number, number]; aisles: number; shelf_rows_per_aisle: number };
/** `robot.model` is the id of the selected arm; absent means the built-in one ("robotstudio_so101").
 *  `robot.suggested` is the arm the backend picked for the job when the scene was built. */
export type Scene = {
  scene_id: string;
  revision: number;
  scenery: Scenery;
  robot?: { model?: string; suggested?: { id: string; reason: string } };
  objects?: { instance_id: string; asset_id: string; params?: { name?: string; source_url?: string | null; spec?: LabwareSpec } }[];
};
export type RobotCard = { params: { upper_arm_length: number; forearm_length: number }; reason: string; reach_m: number };
export type SceneBundle = { scene: Scene; brief: Brief | null; robot_card: RobotCard };
export type SessionMode = "edit" | "live";
export type Session = { session_id: string; wss_url: string; token: string; mode: SessionMode; policy: string | null };
export type Pose = { pos: [number, number, number]; quat: [number, number, number, number] };
export type Test = { test_id: string; metric: "success_rate" | "count"; value: number; threshold: number; pass: boolean };
export type Report = { overall_pass: boolean; episodes_per_test: number; tests: Test[]; error?: string };
export type BomLine = {
  line: number;
  part: string;
  qty: number;
  unit_price_cents: number | null;
  price_confidence: "listed" | "reseller" | "estimate";
  supplier?: string | null;
  source_url?: string | null;
  listed_price?: { amount: number; currency: string } | null;
  other_prices?: { supplier: string; unit_price: number; currency: string; source_url: string }[];
};
export type Bom = { lines: BomLine[]; total_cents: number; total_is_complete: boolean; prices_as_of: string | null; fx: { source_url: string }; notes: string[]; search_provider: string };
export type ServoSpec = {
  model_stall_torque_nm: number;
  note: string;
  readings: { stall_torque_kg_cm: number; stall_torque_nm: number; stall_torque_voltage_v: number | null; source_url: string; retrieved_at: string }[];
};
export type Quote = { quote_id: string; price_cents: number; currency: string; validation_pass: boolean };
export type Credits = { credits: number; pack: { name: string; price: number; currency: string; credits: number } };
export type Config = { llm: string | null; creem_mode: "off" | "test" | "live"; keenable_key: boolean; gpu_provider: "local" | "verda" };
export type Job = { job_id: string; status: string; error?: string; scene_id: string; payment: { status: string; method?: string }; download_url: string | null; validation_report: Report | null };
export type Checkout = { job_id?: string; mode: string; checkout_url: string; note?: string };
/** Training is paid in two parts: the compute fee before the run, the result fee after a passed test report. Prices in cents. */
export type TrainingPart = "compute" | "result";
type Paid = { unlocked: boolean; method: "creem" | "dev_simulated" | "free" | "bypass" | null };
export type TrainingAccess = {
  scene_id: string;
  creem_mode: Config["creem_mode"];
  bypass?: boolean; // the backend allows skipping the paywall (PAYWALL_BYPASS, demos only)
  compute: Paid & { price: number; currency: string; est_gpu_minutes: number; cache_hit: boolean };
  result: Paid & { status: "testing" | "not_passed" | "passed"; price: number | null; currency: string; points_above: number | null; range: [number, number] };
};
export type TrainingStatus = "starting" | "queued" | "running" | "done" | "failed" | "stopped";
export type TrainingProgress = { timesteps: number; total_timesteps: number; steps_per_s: number; elapsed_s: number; finished: boolean; eval_mean_reward: number | null; best_mean_reward: number | null };
export type TrainingRun = {
  run_id: string;
  scene_id: string | null;
  /** "pick_place_gpu" (the default, GPU simulation) / "pick_place" (CPU): pick-and-place in the customer's own scene;
   * "arm" etc.: generic templates. */
  preset: string;
  /** The scene revision (layout version) the run practises in, for scene presets. */
  scene_revision?: number | null;
  status: TrainingStatus;
  created_at: string;
  provider: "local" | "verda";
  env_id?: string;
  n_envs?: number;
  total_timesteps?: number;
  progress: TrainingProgress | null;
  models: { best: boolean; final: boolean };
  log_tail: string[];
  error: string | null;
  worker_note?: string;
  local_dir: string | null;
  decision: { accept: boolean; note: string; at: string } | null;
};
export type GpuWorker = { provider: string; status: "starting" | "ready" | "error" | "deleted"; instance_type: string | null; price_per_hour: number | null; currency: string | null; location: string | null; error: string | null; log: string[] };
/** What practice runs run on, e.g. label "8x NVIDIA RTX PRO 6000 (96 GB) on Verda" or "... on this machine". */
export type GpuHardware = { provider: string; instance_type: string | null; gpu: string | null; gpu_count: number | null; gpu_memory_gb: number | null; label: string };
export type TrainingInfo = { provider: "local" | "verda"; worker: GpuWorker | null; presets: string[]; active_runs: number; idle_minutes: number; hardware?: GpuHardware };
/** Training curves: tag (e.g. "rollout/ep_rew_mean") -> [practice step, value] points, oldest first. */
export type TrainingScalars = { run_id: string; series: Record<string, [number, number][]>; updated_at: number | string | null };
export type Evaluation = { env_id: string; model: string; episodes: number; mean_return: number; std_return: number; mean_length: number; successes: number | null; success_rate: number | null };
export type ChatMessage = { role: "user" | "assistant"; content: string; changed?: boolean };
export type LabwareSpec = {
  schema: string;
  id: string;
  name: string;
  kind: "well_plate" | "tube_rack" | "tube" | "tip_box" | "dish" | "beaker" | "bottle" | "box" | "pipette" | "instrument";
  size_m: [number, number, number];
  grid: { rows: number; cols: number; pitch_m: number; hole_diameter_m: number | null; depth_m: number | null } | null;
  source: { url: string | null; title: string | null; retrieved_at: string | null; method: "structured" | "text" | "default" };
  confidence: "read" | "partial" | "default";
};
export type LabwareAsset = {
  id: string;
  kind: "labware";
  name: string;
  note: string;
  glyph: "arm" | "arm_long" | "gantry" | "mobile" | "plate" | "rack" | "dish" | "tips" | "beaker" | "bottle" | "box" | "pipette" | "instrument";
  placeholder: true;
  source_url: string | null;
  spec: LabwareSpec;
};
export type LabwareSearch = { query: string; assets: LabwareAsset[]; search_provider: string; searched: string[]; error?: string };

async function call<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(API_URL + path, body === undefined ? undefined : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!res.ok) {
    const detail = await res.json().then((d) => d.detail).catch(() => null);
    throw new Error(typeof detail === "string" ? detail : `Request failed (${res.status})`);
  }
  return res.json();
}

export const api = {
  config: () => call<Config>("/api/config"),
  brief: (prompt: string) => call<Brief>("/api/brief", { prompt }),
  briefChat: (brief: Brief, messages: ChatMessage[], scene_id?: string) =>
    call<{ reply: string; changed: boolean; brief: Brief; scene?: SceneBundle }>("/api/brief/chat", { brief, messages, scene_id }),
  buildScene: (brief: Brief, scene_id: string, prompt?: string) => call<SceneBundle>("/api/scene", { brief, scene_id, prompt }),
  scene: (scene_id: string) => call<SceneBundle>(`/api/scene/${scene_id}`),
  saveLayout: (scene_id: string, poses: Record<string, Pose>) => call<SceneBundle>(`/api/scene/${scene_id}/layout`, { poses }),
  robots: () => call<{ robots: string[]; default: string }>("/api/robots"),
  setRobot: (scene_id: string, robot_id: string) => call<SceneBundle>(`/api/scene/${scene_id}/robot`, { robot_id }),
  feedback: (scene_id: string, text: string) => call<{ saved: number }>(`/api/scene/${scene_id}/feedback`, { text }),
  session: (scene_id: string, mode: SessionMode) => call<Session>("/api/session", { scene_id, mode }),
  validate: (scene_id: string) => call<{ status: "running" | "done"; report: Report | null }>("/api/validate", { scene_id }),
  bom: (scene_id: string) => call<Bom>(`/api/bom?scene_id=${scene_id}`),
  servoSpec: () => call<ServoSpec>("/api/spec/servo"),
  quote: (scene_id: string) => call<Quote>("/api/quote", { scene_id }),
  checkout: (quote_id: string, account: string) => call<Checkout>("/api/checkout", { quote_id, account }),
  credits: (account: string) => call<Credits>(`/api/credits?account=${account}`),
  creditsCheckout: (account: string, scene_id: string) => call<Checkout>("/api/credits/checkout", { account, scene_id }),
  retrain: (account: string, scene_id: string) => call<{ job_id: string; credits: number }>("/api/retrain", { account, scene_id }),
  trainingAccess: (scene_id: string, account: string) => call<TrainingAccess>(`/api/training/access?scene_id=${scene_id}&account=${account}`),
  trainingBypass: (scene_id: string, account: string, part: TrainingPart) => call<{ unlocked: boolean }>("/api/training/bypass", { scene_id, account, part }),
  trainingCheckout: (scene_id: string, account: string, part: TrainingPart) => call<Checkout>("/api/training/checkout", { scene_id, account, part }),
  job: (job_id: string) => call<Job>(`/api/jobs/${job_id}`),
  trainingInfo: () => call<TrainingInfo>("/api/training/status"),
  trainings: (scene_id: string) => call<TrainingRun[]>(`/api/training?scene_id=${scene_id}`),
  allTrainings: () => call<TrainingRun[]>("/api/training"),
  /** Without a preset the backend's default trains (pick_place_gpu: the GPU simulation, CPU fallback on the worker). */
  startTraining: (scene_id: string, preset?: string, total_timesteps?: number) => call<TrainingRun>("/api/training", { scene_id, preset, total_timesteps }),
  training: (run_id: string) => call<TrainingRun>(`/api/training/${run_id}`),
  stopTraining: (run_id: string) => call<TrainingRun>(`/api/training/${run_id}/stop`, {}),
  decideTraining: (run_id: string, accept: boolean, note = "") => call<TrainingRun>(`/api/training/${run_id}/decision`, { accept, note }),
  trainingScalars: (run_id: string, since?: number) => call<TrainingScalars>(`/api/training/${run_id}/scalars${since !== undefined ? `?since=${since}` : ""}`),
  evaluateTraining: (run_id: string, episodes = 5) => call<Evaluation>(`/api/training/${run_id}/evaluate?episodes=${episodes}`),
  labwareSearch: (q: string) => call<LabwareSearch>(`/api/labware/search?q=${encodeURIComponent(q)}`),
  labwareSuggest: (prompt: string, items: string[]) => call<{ queries: string[]; assets: LabwareAsset[]; by: "claude" | "rules"; robot: { id: string; reason: string } | null }>("/api/labware/suggest", { prompt, items }),
  labwareCatalog: () => call<{ assets: LabwareAsset[] }>("/api/labware/catalog"),
  addLabware: (scene_id: string, body: { spec: LabwareSpec; name?: string; source_url?: string | null; pos?: [number, number] }) => call<SceneBundle>(`/api/scene/${scene_id}/labware`, body),
  removeLabware: (scene_id: string, instance_id: string) => call<SceneBundle>(`/api/scene/${scene_id}/labware/${encodeURIComponent(instance_id)}/remove`, {}),
};

/** Graphs and the live view of a practice run are served (proxied from the GPU machine) by the backend. */
export const trainingUrls = (run_id: string) => ({
  tensorboard: `${API_URL}/api/training/${run_id}/tb/`,
  play: (model: "auto" | "best" | "final" = "auto") => `${API_URL}/api/training/${run_id}/play.mjpg?model=${model}&t=${Date.now()}`,
});

/** Anonymous account id kept in this browser; credits are attached to it. */
export function accountId(): string {
  let id = localStorage.getItem("kone_account");
  if (!id) {
    id = `acct_${crypto.randomUUID().slice(0, 12)}`;
    localStorage.setItem("kone_account", id);
  }
  return id;
}

export const money = (cents: number, currency = "EUR") => new Intl.NumberFormat("en-IE", { style: "currency", currency }).format(cents / 100);
export const when = (iso?: string | null) => (iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "");
export const words = (id: string) => id.replace(/_/g, " ");
