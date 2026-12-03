/** Wire format of the live sim server (contracts/sim_*.example.json). MuJoCo frame: z up, quaternions [w, x, y, z]. */

export type Vec3 = [number, number, number];
export type Quat = [number, number, number, number];
<<<<<<< HEAD
export type ManifestGeom = { type: "box" | "sphere" | "cylinder" | "capsule" | "mesh"; size: number[]; pos: Vec3; quat: Quat; rgba: [number, number, number, number]; mesh?: string };
/** [byte offset, element count] into the session's mesh buffer (GET <sim server>/sessions/<id>/meshes). */
export type MeshSpan = [number, number];
export type SimManifest = {
  schema: "sim_manifest/v1";
  mode: "edit" | "live";
  bodies: Record<string, ManifestGeom[]>;
  draggable: string[];
  spawnable: string[];
  robot?: { asset_id: string; name: string; role: string };
  /** Height of the surface items rest on; dragged objects are held at or just above it. */
  surface_z?: number;
  /** Where to put the camera for this layout. */
  view?: { eye: Vec3; target: Vec3 };
  /** Present when some geoms are meshes: float32 xyz vertices and uint32 triangle indices per mesh name. */
  meshes?: Record<string, { vertices: MeshSpan; faces: MeshSpan }>;
  mesh_bytes?: number;
};
=======
/** A geom of type "mesh" names its mesh in `mesh`; the geometry is in the manifest's `meshes`. */
export type ManifestGeom = { type: "box" | "sphere" | "cylinder" | "capsule" | "mesh"; size: number[]; pos: Vec3; quat: Quat; rgba: [number, number, number, number]; mesh?: string };
/** `vertices` is a flat x,y,z array in the mesh's own frame (metres); `faces` is a flat array of vertex indices, three per triangle. */
export type ManifestMesh = { vertices: number[]; faces: number[] };
export type SimManifest = { schema: "sim_manifest/v1"; robot?: string; mode: "edit" | "live"; bodies: Record<string, ManifestGeom[]>; draggable: string[]; spawnable: string[]; meshes?: Record<string, ManifestMesh> };
>>>>>>> c1c92949adb08cd4727682f9d220ca9afbb0e3c6
export type SimStatus = { phase: string; items_packed: number; items_total: number; target: string | null; held: string | null };
export type SimState = { schema: "sim_state/v1"; t: number; bodies: Record<string, { pos: Vec3; quat: Quat }>; status: SimStatus };
export type SimEvent =
  | { type: "drag"; body: string; target_pos: Vec3 }
  | { type: "push"; body: string; force: Vec3; duration_s: number }
  | { type: "spawn"; item_id: string }
  | { type: "reset" };
