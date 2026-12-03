import type { Vec3 } from "@/lib/scene/types";

/** Axis-aligned box in MuJoCo coordinates: centre position and full extents. */
export type SceneryBox = { pos: Vec3; size: Vec3 };

export type Scenery = {
  /** Side length of the square floor, metres. */
  side: number;
  floor: SceneryBox;
  walls: SceneryBox[];
  posts: SceneryBox[];
  boards: SceneryBox[];
  stock: SceneryBox[];
  tape: SceneryBox[];
};

const RACK = { depth: 1.0, bay: 2.7, height: 2.4, levels: [0.1, 0.85, 1.6], aisle: 3.0, post: 0.08, board: 0.04 };
/** Distance from the robot cell (centred on the origin) to the south wall. */
const STATION_CLEARANCE = 5;
const WALL = { height: 6, thickness: 0.2 };
/** Half the side of the robot cell; objects can be placed anywhere inside it. */
export const CELL_HALF = 3.5;

/** Deterministic 0..9 so the stock on the shelves doesn't reshuffle between renders. */
const hash = (...n: number[]) => (n.reduce((h, v, i) => h ^ Math.imul(v + 1, [73856093, 19349663, 83492791][i]), 0) >>> 0) % 10;

/** Warehouse scenery drawn in three.js only; it is never compiled to MJCF. */
export function buildScenery(brief: { floor_area_m2: number; aisles: number }): Scenery {
  const side = Math.sqrt(brief.floor_area_m2);
  const y0 = -STATION_CLEARANCE;
  const y1 = side - STATION_CLEARANCE;
  const cy = (y0 + y1) / 2;
  const t = WALL.thickness;

  const walls: SceneryBox[] = [
    { pos: [0, y0, WALL.height / 2], size: [side, t, WALL.height] },
    { pos: [0, y1, WALL.height / 2], size: [side, t, WALL.height] },
    { pos: [-side / 2, cy, WALL.height / 2], size: [t, side, WALL.height] },
    { pos: [side / 2, cy, WALL.height / 2], size: [t, side, WALL.height] },
  ];

  const pitch = RACK.depth + RACK.aisle;
  const rows = Math.max(1, Math.min(brief.aisles + 1, Math.floor((side - 2) / pitch)));
  const start = 6;
  const bays = Math.max(1, Math.floor((y1 - 2 - start) / RACK.bay));
  const posts: SceneryBox[] = [];
  const boards: SceneryBox[] = [];
  const stock: SceneryBox[] = [];

  for (let r = 0; r < rows; r++) {
    const x = (r - (rows - 1) / 2) * pitch;
    for (let b = 0; b <= bays; b++) {
      const y = start + b * RACK.bay;
      for (const dx of [-1, 1]) posts.push({ pos: [x + (dx * RACK.depth) / 2, y, RACK.height / 2], size: [RACK.post, RACK.post, RACK.height] });
      if (b === bays) continue;
      RACK.levels.forEach((z, l) => {
        boards.push({ pos: [x, y + RACK.bay / 2, z], size: [RACK.depth, RACK.bay, RACK.board] });
        if (hash(r, b, l) < 6) {
          const h = 0.35 + hash(b, l, r) * 0.03;
          stock.push({ pos: [x, y + RACK.bay / 2, z + RACK.board / 2 + h / 2], size: [0.8, 1.1 + hash(l, r, b) * 0.1, h] });
        }
      });
    }
  }

  // Floor tape marking the robot cell, the only part of the warehouse with physics.
  const c = CELL_HALF;
  const tape: SceneryBox[] = [
    { pos: [0, -c, 0.002], size: [2 * c, 0.08, 0.004] },
    { pos: [0, c, 0.002], size: [2 * c, 0.08, 0.004] },
    { pos: [-c, 0, 0.002], size: [0.08, 2 * c, 0.004] },
    { pos: [c, 0, 0.002], size: [0.08, 2 * c, 0.004] },
  ];

  return { side, floor: { pos: [0, cy, -0.01], size: [side, side, 0.02] }, walls, posts, boards, stock, tape };
}
