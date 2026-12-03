import { z } from "zod";

export const Vec3 = z.tuple([z.number(), z.number(), z.number()]);
export type Vec3 = z.infer<typeof Vec3>;

export const GeomShape = z.enum(["box", "sphere", "cylinder", "capsule"]);
export type GeomShape = z.infer<typeof GeomShape>;

/** Sizes follow MuJoCo: box = half-extents, sphere = [r], cylinder/capsule = [r, halfLength] along local z. */
export const Geom = z.object({
  shape: GeomShape,
  size: z.array(z.number().positive()).min(1).max(3),
  pos: Vec3.optional(),
  euler: Vec3.optional(),
  color: z.string().optional(),
  /** Kilograms; overrides the default density when set. */
  mass: z.number().positive().optional(),
});
export type Geom = z.infer<typeof Geom>;

export type Joint = {
  type: "hinge" | "slide";
  axis: Vec3;
  range?: [number, number];
};

export type Body = {
  name: string;
  pos?: Vec3;
  joint?: Joint;
  geoms: Geom[];
  children?: Body[];
};

export const RobotTemplate = z.enum(["quadruped", "arm", "humanoid", "hopper"]);
export type RobotTemplate = z.infer<typeof RobotTemplate>;

export type SceneObject = {
  id: string;
  name: string;
  kind: "robot" | "prop";
  template?: RobotTemplate;
  color: string;
  /** World position in MuJoCo coordinates (z-up, metres). */
  position: Vec3;
  /** Rotation about world z, in degrees. */
  yaw: number;
  fixed: boolean;
  root: Body;
};

export type PaletteAsset =
  | { key: string; name: string; kind: "robot"; template: RobotTemplate; color: string; description: string }
  | { key: string; name: string; kind: "prop"; geoms: Geom[]; fixed: boolean; color: string; description: string };

export type ChatMessage = { id: string; role: "user" | "assistant"; content: string; changes?: number };
