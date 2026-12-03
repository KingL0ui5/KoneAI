import { z } from "zod";
import { Geom, RobotTemplate, Vec3 } from "./types";

export const SceneAction = z.discriminatedUnion("type", [
  z.object({ type: z.literal("add_robot"), template: RobotTemplate, name: z.string().optional(), position: Vec3.optional(), color: z.string().optional() }),
  z.object({ type: z.literal("add_prop"), name: z.string(), geoms: z.array(Geom).min(1), position: Vec3.optional(), color: z.string().optional(), fixed: z.boolean().optional() }),
  z.object({ type: z.literal("move"), id: z.string(), position: Vec3 }),
  z.object({ type: z.literal("rotate"), id: z.string(), yaw: z.number() }),
  z.object({ type: z.literal("set_color"), id: z.string(), color: z.string() }),
  z.object({ type: z.literal("remove"), id: z.string() }),
  z.object({ type: z.literal("clear") }),
]);
export type SceneAction = z.infer<typeof SceneAction>;

export const GeneratedAsset = z.object({
  name: z.string(),
  description: z.string().default(""),
  color: z.string().default("#94a3b8"),
  fixed: z.boolean().default(false),
  geoms: z.array(Geom).min(1).max(24),
});
export type GeneratedAsset = z.infer<typeof GeneratedAsset>;

/** Drops invalid actions individually instead of rejecting the whole LLM response. */
export function parseActions(raw: unknown): SceneAction[] {
  if (!Array.isArray(raw)) return [];
  return raw.flatMap((a) => {
    const r = SceneAction.safeParse(a);
    return r.success ? [r.data] : [];
  });
}

export type SceneSummary = { id: string; name: string; kind: string; template?: string; position: Vec3; yaw: number; color: string }[];
