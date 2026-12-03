import type { Body, Geom, SceneObject, Vec3 } from "@/lib/scene/types";
import type { ArmParams, BriefItem, WarehouseBrief } from "./brief";

/** Table-top height; the packing station is the only part of the warehouse with physics. */
export const TABLE_H = 0.75;

const hinge = (axis: Vec3, range: [number, number]) => ({ type: "hinge" as const, axis, range });
const JAW = "#d4d4d8";

/** SO-101-class arm: 5 joints + gripper, same STS3215 servo at every joint, only link lengths change. */
export function so101Arm({ upper_arm_length: upper, forearm_length: fore }: ArmParams): Body {
  return {
    name: "base",
    geoms: [{ shape: "cylinder", size: [0.05, 0.025], pos: [0, 0, 0.025], color: "#27272a" }],
    children: [
      {
        name: "shoulder_pan",
        pos: [0, 0, 0.05],
        joint: hinge([0, 0, 1], [-110, 110]),
        geoms: [{ shape: "box", size: [0.03, 0.03, 0.03], pos: [0, 0, 0.03] }],
        children: [
          {
            name: "shoulder_lift",
            pos: [0, 0, 0.06],
            joint: hinge([0, 1, 0], [-100, 100]),
            geoms: [{ shape: "capsule", size: [0.018, upper / 2], pos: [0, 0, upper / 2] }],
            children: [
              {
                name: "elbow_flex",
                pos: [0, 0, upper],
                joint: hinge([0, 1, 0], [-100, 90]),
                geoms: [{ shape: "capsule", size: [0.016, fore / 2], pos: [0, 0, fore / 2] }],
                children: [
                  {
                    name: "wrist_flex",
                    pos: [0, 0, fore],
                    joint: hinge([0, 1, 0], [-95, 95]),
                    geoms: [{ shape: "box", size: [0.02, 0.02, 0.025], pos: [0, 0, 0.025] }],
                    children: [
                      {
                        name: "wrist_roll",
                        pos: [0, 0, 0.05],
                        joint: hinge([0, 0, 1], [-160, 160]),
                        geoms: [
                          { shape: "box", size: [0.025, 0.015, 0.01], pos: [0, 0, 0.01], color: JAW },
                          { shape: "box", size: [0.005, 0.012, 0.03], pos: [-0.02, 0, 0.05], color: JAW },
                        ],
                        children: [
                          {
                            name: "gripper",
                            pos: [0.02, 0, 0.02],
                            joint: hinge([0, 1, 0], [-10, 100]),
                            geoms: [{ shape: "box", size: [0.005, 0.012, 0.03], pos: [0, 0, 0.03], color: JAW }],
                          },
                        ],
                      },
                    ],
                  },
                ],
              },
            ],
          },
        ],
      },
    ],
  };
}

/** Open-topped container from half-extents [x, y, z] and wall thickness t. */
function openBox([x, y, z]: Vec3, t: number): Geom[] {
  return [
    { shape: "box", size: [x, y, t / 2], pos: [0, 0, t / 2] },
    { shape: "box", size: [t / 2, y, z], pos: [x - t / 2, 0, z] },
    { shape: "box", size: [t / 2, y, z], pos: [-x + t / 2, 0, z] },
    { shape: "box", size: [x, t / 2, z], pos: [0, y - t / 2, z] },
    { shape: "box", size: [x, t / 2, z], pos: [0, -y + t / 2, z] },
  ];
}

const ITEM_COLORS: Record<string, string> = { phone_case: "#6f8dff", cable_reel: "#ff6a3d", small_box: "#c9a26b" };

function itemGeom(item: BriefItem): Geom {
  const [a, b, c] = item.size_m;
  return item.shape === "cylinder"
    ? { shape: "cylinder", size: [a / 2, c / 2], pos: [0, 0, c / 2], mass: item.mass_kg }
    : { shape: "box", size: [a / 2, b / 2, c / 2], pos: [0, 0, c / 2], mass: item.mass_kg };
}

const TOTE_POS: Vec3 = [0.17, 0.15, TABLE_H];
const CARTON_POS: Vec3 = [0.17, -0.16, TABLE_H];

/** The physics part of the scene: table, arm, tote, carton and the accepted items, stacked in the tote. */
export function buildStation(brief: WarehouseBrief, arm: ArmParams): SceneObject[] {
  const object = (id: string, name: string, kind: SceneObject["kind"], color: string, position: Vec3, fixed: boolean, root: Body): SceneObject => ({
    id,
    name,
    kind,
    color,
    position,
    yaw: 0,
    fixed,
    root,
  });

  const legs = ([[1, 1], [1, -1], [-1, 1], [-1, -1]] as const).map(([x, y]): Geom => ({ shape: "box", size: [0.02, 0.02, (TABLE_H - 0.04) / 2], pos: [x * 0.37, y * 0.32, (TABLE_H - 0.04) / 2] }));
  const objects = [
    object("table_0", "Packing table", "prop", "#a8a29e", [0, 0, 0], true, { name: "root", geoms: [{ shape: "box", size: [0.4, 0.35, 0.02], pos: [0, 0, TABLE_H - 0.02] }, ...legs] }),
    object("robot_0", "SO-101 arm", "robot", "#ff4f2e", [-0.17, 0, TABLE_H], true, so101Arm(arm)),
    object("tote_0", "Tote", "prop", "#4b5563", TOTE_POS, true, { name: "root", geoms: openBox([0.15, 0.1, 0.05], 0.01) }),
    object("carton_0", "Shipping carton", "prop", "#b7834f", CARTON_POS, false, { name: "root", geoms: openBox([0.125, 0.1, 0.075], 0.006) }),
  ];

  // Two columns along y inside the tote; items stack upwards within a column.
  const heights = [0.01, 0.01];
  brief.items
    .filter((i) => i.accepted)
    .forEach((item, n) => {
      const col = n % 2;
      const pos: Vec3 = [TOTE_POS[0], TOTE_POS[1] + (col ? 0.05 : -0.05), +(TOTE_POS[2] + heights[col]).toFixed(3)];
      heights[col] += item.size_m[2] + 0.005;
      objects.push(object(`${item.item_id}_${n}`, item.item_id.replace(/_/g, " "), "prop", ITEM_COLORS[item.item_id] ?? "#94a3b8", pos, false, { name: "root", geoms: [itemGeom(item)] }));
    });
  return objects;
}

/** Matches quote/v1 `config_hash`, e.g. so101_u019_f013_pick_place_v1. */
export function configHash(arm: ArmParams, templateId: string): string {
  const mm = (m: number) => String(Math.round(m * 100)).padStart(3, "0");
  return `so101_u${mm(arm.upper_arm_length)}_f${mm(arm.forearm_length)}_${templateId}`;
}
