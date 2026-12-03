/** Wire format of the live sim server (contracts/sim_*.example.json). MuJoCo frame: z up, quaternions [w, x, y, z]. */

export type Vec3 = [number, number, number];
export type Quat = [number, number, number, number];
/** A geom of type "mesh" names its mesh in `mesh`; the geometry is in the manifest's `meshes`. */
export type ManifestGeom = { type: "box" | "sphere" | "cylinder" | "capsule" | "mesh"; size: number[]; pos: Vec3; quat: Quat; rgba: [number, number, number, number]; mesh?: string };
/** `vertices` is a flat x,y,z array in the mesh's own frame (metres); `faces` is a flat array of vertex indices, three per triangle. */
export type ManifestMesh = { vertices: number[]; faces: number[] };
/** What drives the arm in a live session: a trained policy from an accepted practice run, or the scripted planner. */
export type SimController = "learned_policy_v1" | "scripted_motion_planner_v1";
/** `controller` is null in an edit session. `policy_note` says why the scripted planner drives (no accepted run, or it failed to load). */
export type SimBrain = { controller?: SimController | null; policy_run_id?: string | null; policy_note?: string | null };
/** `labware` describes the imported labware pieces, by body name. */
export type SimManifest = SimBrain & {
  schema: "sim_manifest/v1";
  robot?: string;
  mode: "edit" | "live";
  bodies: Record<string, ManifestGeom[]>;
  draggable: string[];
  spawnable: string[];
  meshes?: Record<string, ManifestMesh>;
  labware?: Record<string, { name: string; kind: string; source_url: string | null }>;
};
export type ProtocolStatus = { scripted?: boolean; k: number; n: number; kind: string; slot: string | null; labware: string | null; tip_error_mm: number | null; reached: number; missed: number; target_pos?: [number, number, number] | null };
export type SimStatus = SimBrain & { phase: string; items_packed: number; items_total: number; target: string | null; held: string | null; protocol?: ProtocolStatus | null };

/** Customer-facing line for who drives the arm (copy rules: "your robot's brain", "practice run"). */
export const brainLabel = (b: SimBrain) =>
  b.controller === "learned_policy_v1"
    ? `Your robot's brain from practice run ${b.policy_run_id ?? ""}`.trim()
    : b.controller === "scripted_motion_planner_v1"
      ? `Scripted planner, ${b.policy_note ?? "no practice run accepted yet"}`
      : null;
export type SimState = { schema: "sim_state/v1"; t: number; bodies: Record<string, { pos: Vec3; quat: Quat }>; status: SimStatus };
export type SimEvent =
  | { type: "drag"; body: string; target_pos: Vec3 }
  | { type: "push"; body: string; force: Vec3; duration_s: number }
  | { type: "spawn"; item_id: string }
  | { type: "reset" };
