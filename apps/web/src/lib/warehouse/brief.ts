import { z } from "zod";
import { Vec3 } from "@/lib/scene/types";

/** Link-length presets for the SO-101-class arm. Presets (not sliders) let trained configurations be reused. */
export const ARM_PRESETS = {
  upper_arm_length: [0.11, 0.15, 0.19],
  forearm_length: [0.13, 0.17, 0.21],
} as const;
export type ArmParam = keyof typeof ARM_PRESETS;
export type ArmParams = Record<ArmParam, number>;
export const DEFAULT_ARM: ArmParams = { upper_arm_length: 0.11, forearm_length: 0.13 };

export const LIMITS = { minSizeM: 0.02, maxSizeM: 0.15 };

/** Placeholder: scales the unverified ~0.5 kg vendor payload by reach. Replace with the actuator_model/v1 torque check. */
export function payloadKg(arm: ArmParams): number {
  const base = DEFAULT_ARM.upper_arm_length + DEFAULT_ARM.forearm_length;
  return +((0.5 * base) / (arm.upper_arm_length + arm.forearm_length)).toFixed(2);
}

export const BriefItem = z.object({
  item_id: z.string(),
  shape: z.enum(["box", "cylinder"]),
  /** Full extents in metres; cylinders are [diameter, diameter, height]. */
  size_m: Vec3,
  mass_kg: z.number().positive(),
  mass_estimated: z.boolean(),
  accepted: z.boolean(),
  reject_reason: z.string().optional(),
});
export type BriefItem = z.infer<typeof BriefItem>;

export const WarehouseBrief = z.object({
  schema: z.literal("warehouse_brief/v1"),
  floor_area_m2: z.number().positive(),
  aisles: z.number().int().min(1),
  shelf_rows_per_aisle: z.number().int().min(1),
  items: z.array(BriefItem),
  task: z.object({ template_id: z.string(), from: z.string(), to: z.string() }),
  assumptions: z.array(z.string()),
});
export type WarehouseBrief = z.infer<typeof WarehouseBrief>;

export function checkItem(item: BriefItem, arm: ArmParams): BriefItem {
  const max = Math.max(...item.size_m);
  const min = Math.min(...item.size_m);
  const payload = payloadKg(arm);
  const reject_reason =
    max > LIMITS.maxSizeM
      ? `larger than the ${LIMITS.maxSizeM * 100} cm item limit`
      : min < LIMITS.minSizeM
        ? `thinner than the ${LIMITS.minSizeM * 100} cm minimum`
        : item.mass_kg > payload
          ? `heavier than the ${payload} kg payload at these link lengths`
          : undefined;
  return { ...item, accepted: !reject_reason, reject_reason };
}

type CatalogItem = Omit<BriefItem, "accepted" | "reject_reason" | "mass_estimated"> & { keywords: RegExp };

/** Offline stand-in for the LLM (and later Keenable-sourced specs): typical sizes and masses by keyword. */
const CATALOG: CatalogItem[] = [
  { item_id: "phone_case", keywords: /phone ?case/i, shape: "box", size_m: [0.15, 0.08, 0.02], mass_kg: 0.05 },
  { item_id: "cable_reel", keywords: /cable|reel/i, shape: "cylinder", size_m: [0.1, 0.1, 0.04], mass_kg: 0.2 },
  { item_id: "small_box", keywords: /small box|boxes|parcel/i, shape: "box", size_m: [0.12, 0.1, 0.06], mass_kg: 0.15 },
  { item_id: "large_box", keywords: /large box|big box|40 ?cm/i, shape: "box", size_m: [0.4, 0.3, 0.3], mass_kg: 3 },
];
const DEFAULT_ITEMS = ["phone_case", "cable_reel", "small_box"];

export function briefFromPrompt(prompt: string, arm: ArmParams = DEFAULT_ARM): WarehouseBrief {
  const area = /([\d][\d,.]*)\s*(?:m²|m2|sq\.?\s*m|square met)/i.exec(prompt);
  const floor_area_m2 = area ? Math.min(20000, Math.max(100, parseFloat(area[1].replace(/,/g, "")))) : 1200;
  const matched = CATALOG.filter((c) => c.keywords.test(prompt));
  const picked = matched.length ? matched : CATALOG.filter((c) => DEFAULT_ITEMS.includes(c.item_id));
  return {
    schema: "warehouse_brief/v1",
    floor_area_m2,
    aisles: Math.min(12, Math.max(2, Math.round(Math.sqrt(floor_area_m2) / 5))),
    shelf_rows_per_aisle: 2,
    items: picked.map(({ keywords: _, ...c }) => checkItem({ ...c, mass_estimated: true, accepted: true }, arm)),
    task: { template_id: "pick_place_v1", from: "tote", to: "shipping_carton" },
    assumptions: [
      area ? `floor area read from the prompt` : "floor area assumed (none given)",
      matched.length ? "item sizes and masses are typical values" : "no items recognised; showing example items",
      "one packing station shown",
    ],
  };
}
