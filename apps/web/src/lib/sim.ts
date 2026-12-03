/** Wire format of the live sim server (contracts/sim_*.example.json). MuJoCo frame: z up, quaternions [w, x, y, z]. */

export type Vec3 = [number, number, number];
export type Quat = [number, number, number, number];
export type ManifestGeom = { type: "box" | "sphere" | "cylinder" | "capsule"; size: number[]; pos: Vec3; quat: Quat; rgba: [number, number, number, number] };
export type SimManifest = { schema: "sim_manifest/v1"; mode: "edit" | "live"; bodies: Record<string, ManifestGeom[]>; draggable: string[]; spawnable: string[] };
export type SimStatus = { phase: string; items_packed: number; items_total: number; target: string | null; held: string | null };
export type SimState = { schema: "sim_state/v1"; t: number; bodies: Record<string, { pos: Vec3; quat: Quat }>; status: SimStatus };
export type SimEvent =
  | { type: "drag"; body: string; target_pos: Vec3 }
  | { type: "push"; body: string; force: Vec3; duration_s: number }
  | { type: "spawn"; item_id: string }
  | { type: "reset" };
