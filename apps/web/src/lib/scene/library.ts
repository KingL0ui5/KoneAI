import type { Geom, PaletteAsset } from "./types";
import { ROBOT_TEMPLATES } from "./templates";

export const PROP_LIBRARY: Record<string, { name: string; description: string; color: string; fixed: boolean; geoms: Geom[] }> = {
  crate: { name: "Crate", description: "0.4 m movable box", color: "#b7834f", fixed: false, geoms: [{ shape: "box", size: [0.2, 0.2, 0.2], pos: [0, 0, 0.2] }] },
  ball: { name: "Ball", description: "Rolling sphere, r = 0.15 m", color: "#ef4444", fixed: false, geoms: [{ shape: "sphere", size: [0.15], pos: [0, 0, 0.15] }] },
  ramp: { name: "Ramp", description: "15° static incline", color: "#64748b", fixed: true, geoms: [{ shape: "box", size: [1, 0.5, 0.03], pos: [0, 0, 0.26], euler: [0, -15, 0] }] },
  wall: { name: "Wall", description: "Static barrier", color: "#475569", fixed: true, geoms: [{ shape: "box", size: [0.05, 1, 0.4], pos: [0, 0, 0.4] }] },
  table: {
    name: "Table",
    description: "Static table for manipulation",
    color: "#a16207",
    fixed: true,
    geoms: [
      { shape: "box", size: [0.5, 0.35, 0.02], pos: [0, 0, 0.72] },
      ...([[1, 1], [1, -1], [-1, 1], [-1, -1]] as const).map(([x, y]): Geom => ({ shape: "cylinder", size: [0.025, 0.35], pos: [x * 0.45, y * 0.3, 0.35] })),
    ],
  },
  stairs: {
    name: "Stairs",
    description: "4 static steps, 0.1 m rise",
    color: "#334155",
    fixed: true,
    geoms: [0, 1, 2, 3].map((i): Geom => ({ shape: "box", size: [0.15, 0.6, 0.05 * (i + 1)], pos: [i * 0.3, 0, 0.05 * (i + 1)] })),
  },
  pillar: { name: "Pillar", description: "Static cylinder obstacle", color: "#94a3b8", fixed: true, geoms: [{ shape: "cylinder", size: [0.12, 0.5], pos: [0, 0, 0.5] }] },
};

export const BUILTIN_ASSETS: PaletteAsset[] = [
  ...Object.entries(ROBOT_TEMPLATES).map(([template, t]): PaletteAsset => ({
    key: `robot:${template}`,
    name: t.label,
    kind: "robot",
    template: template as keyof typeof ROBOT_TEMPLATES,
    color: "#ff4f2e",
    description: t.description,
  })),
  ...Object.entries(PROP_LIBRARY).map(([key, p]): PaletteAsset => ({ key: `prop:${key}`, kind: "prop", ...p })),
];
