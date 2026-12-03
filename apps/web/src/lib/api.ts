import type { Vec3 } from "@/lib/scene/types";

export const API_URL: string = (import.meta.env.PUBLIC_API_URL as string | undefined) ?? "http://localhost:8000";

export type Quat = [number, number, number, number];
export type Pose = { pos: Vec3; quat: Quat };

export type Sourced = { source_url: string | null; source_title: string | null; retrieved_at: string | null; evidence: string | null };

export type BriefItem = Sourced & {
  item_id: string;
  name: string;
  shape: "box" | "cylinder";
  size_m: Vec3;
  mass_kg: number;
  mass_estimated: boolean;
  size_source: "prompt" | "keenable" | "estimate";
  lookup_status: "pending" | "sourced" | "not_found" | "error" | "skipped";
  lookup_note: string | null;
  count: number;
  accepted: boolean;
  reject_reason: string | null;
};

export type Brief = {
  schema: "warehouse_brief/v1";
  floor_area_m2: number;
  aisles: number;
  items: BriefItem[];
  task: { template_id: string; source: string; target: string };
  assumptions: string[];
  parsed_by: "llm" | "rules";
};

export type SceneObject = Sourced & {
  instance_id: string;
  kind: "shelf" | "pallet" | "item" | "fixture";
  asset_id: string;
  name: string;
  pose: Pose;
  shape: "box" | "cylinder";
  size_m: Vec3;
  mass_kg: number | null;
  color: string;
};

export type PaletteAsset = Sourced & {
  asset_id: string;
  name: string;
  kind: "item" | "fixture";
  shape: "box" | "cylinder";
  size_m: Vec3;
  mass_kg: number;
  mass_estimated: boolean;
  color: string;
};

export type Scene = {
  scene_id: string;
  revision: number;
  prompt: string;
  brief: Brief;
  robot: { instance_id: string; params: Record<string, number>; base_pose: Pose };
  objects: SceneObject[];
  assets: PaletteAsset[];
};

export type RenderGeom = { type: "box" | "cylinder" | "capsule" | "sphere"; size: number[]; pos: Vec3; quat: Quat; rgba: [number, number, number, number] };
export type RenderBody = { name: string; instance: string; kind: "robot" | SceneObject["kind"]; geoms: RenderGeom[] };
export type BodyState = Record<string, Pose>;
export type RenderManifest = { schema: "render/v1"; bodies: RenderBody[]; state: BodyState };

export type Bundle = {
  scene: Scene;
  render: RenderManifest;
  robot: { payload_kg: number; reach_m: number; presets: Record<string, number[]>; shoulder_torque_limit_nm: number; limits: { min_face_m: number; max_size_m: number } };
  builtin_assets: PaletteAsset[];
  config_hash: string;
  practice: { latest: { job_id: string; status: string } | null; ready: boolean; stale: boolean };
  services: { keenable: string; llm: boolean };
  note?: string | null;
};

export type SceneOp =
  | { op: "move_object"; target: string; pose: Pose }
  | { op: "add_object"; asset_id: string; pose: Pose }
  | { op: "remove_object"; target: string }
  | { op: "set_param"; param: string; value: number }
  | { op: "set_brief"; patch: Record<string, number> }
  | { op: "set_item"; target: string; patch: Record<string, number> };

export type Progress = { step: number; stage: "tuning" | "validating"; mean_reward?: number; best_reward?: number; success_rate?: number; params: Record<string, number> };
export type ReportTest = { test_id: string; metric: string; value: number | null; threshold: number | null; pass: boolean; episodes: number };
export type Job = {
  job_id: string;
  status: "queued" | "running" | "validating" | "done" | "failed";
  config_hash: string;
  hyperparams: { episodes: number };
  progress: Progress[];
  report: { suite: string; episodes_per_test: number; practice_episodes: number; tests: ReportTest[]; overall_pass: boolean; method: string } | null;
  policy: { type: string; params: Record<string, number> } | null;
  error?: string;
};

export type SimStatus = { phase: string; target: string | null; held: string | null; items_shelved: number; items_total: number; shelf_full: boolean; dragging: string[] };
export type Session = { session_id: string; wss_url: string; token: string; policy: { job_id: string; params: Record<string, number>; stale: boolean } };

export type BomLine = {
  line: number;
  part: string;
  qty: number;
  listed_price: { amount: number; currency: string } | null;
  supplier: string | null;
  candidate: string | null;
  source_url: string | null;
  retrieved_at: string | null;
  note: string | null;
};
export type Bom = { lines: BomLine[]; built_at: string; note: string };
export type Order = { order_id: string; product: string; status: "awaiting_payment" | "paid"; payment: { simulated?: boolean; via?: string }; quote: { price_pence: number } };
export type Orders = { orders: Order[]; robot_pack_paid: boolean; creem_configured: boolean; products: Record<string, { name: string; price_pence: number; blurb: string }> };

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T>(path: string, body?: unknown, method = body === undefined ? "GET" : "POST"): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { method, headers: body === undefined ? undefined : { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError(0, `Can't reach the backend at ${API_URL}. Start it with "make api".`);
  }
  if (!res.ok) {
    const detail = await res.json().then((d) => d.detail, () => null);
    throw new ApiError(res.status, typeof detail === "string" ? detail : `Request failed (${res.status})`);
  }
  return res.json();
}

export const host = (url: string) => new URL(url).hostname.replace(/^www\./, "");
/** "10:02" in the viewer's local time, from an ISO timestamp. */
export const clock = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
export const cm = (m: number) => `${+(m * 100).toFixed(1)}`;
export const kg = (v: number) => `${+v.toPrecision(3)} kg`;
export const yawOf = (q: Quat) => 2 * Math.atan2(q[3], q[0]);
export const quatOf = (yaw: number): Quat => [Math.cos(yaw / 2), 0, 0, Math.sin(yaw / 2)];
