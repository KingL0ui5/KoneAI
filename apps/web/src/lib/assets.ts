import { api, type LabwareSpec } from "@/lib/api";

export type AssetKind = "robot" | "labware";
export type Asset = {
  id: string;
  kind: AssetKind;
  name: string;
  note: string;
  glyph: "arm" | "arm_long" | "gantry" | "mobile" | "plate" | "rack" | "dish" | "tips" | "beaker" | "bottle" | "box";
  placeholder: true;
  source_url?: string | null;
  spec?: LabwareSpec;
};

const asset = (kind: AssetKind, id: string, name: string, note: string, glyph: Asset["glyph"]): Asset => ({ id, kind, name, note, glyph, placeholder: true });

export const ROBOTS: Asset[] = [
  asset("robot", "bench_arm", "Bench arm", "Current robot in the simulation", "arm"),
  asset("robot", "long_reach_arm", "Long-reach bench arm", "Reaches across a wider bench", "arm_long"),
  asset("robot", "gantry_head", "Gantry pipetting head", "Moves over a fixed deck", "gantry"),
  asset("robot", "mobile_arm", "Mobile base with arm", "Drives between benches", "mobile"),
];

export const LABWARE: Asset[] = [
  asset("labware", "plate_96", "96-well plate", "Standard microplate", "plate"),
  asset("labware", "rack_50ml", "50 mL tube rack", "Holds large conical tubes", "rack"),
  asset("labware", "rack_15ml", "15 mL tube rack", "Holds small conical tubes", "rack"),
  asset("labware", "dish_stack", "Petri dish stack", "Stacked culture dishes", "dish"),
  asset("labware", "tip_box", "Pipette tip box", "Racked disposable tips", "tips"),
  asset("labware", "beaker", "Beaker", "Open glass vessel", "beaker"),
  asset("labware", "reagent_bottle", "Reagent bottle", "Capped stock bottle", "bottle"),
  asset("labware", "transport_box", "Transport box", "Carries samples between stations", "box"),
];

const byId = (id: string) => LABWARE.find((a) => a.id === id)!;

/** Keyword rules: [needle in an item name, assets it suggests]. */
const RULES: [string, Asset[]][] = [
  ["tube", [byId("rack_50ml"), byId("rack_15ml"), byId("transport_box")]],
  ["plate", [asset("labware", "plate_stacker", "Plate stacker", "Holds a column of plates", "box"), asset("labware", "plate_lid", "Plate lid", "Covers a microplate", "plate")]],
  ["dish", [byId("dish_stack")]],
  ["pipet", [byId("tip_box")]],
  ["tip", [byId("tip_box")]],
  ["bottle", [byId("reagent_bottle")]],
  ["reagent", [byId("reagent_bottle")]],
  ["beaker", [byId("beaker")]],
];

/**
 * PLACEHOLDER for the AI suggestion step: deterministic keyword rules over the
 * item names in the user's job. To be replaced by the LLM call; keep the
 * signature's result shape (at most 4 assets).
 */
export function suggestAssets(itemNames: string[]): Asset[] {
  const names = itemNames.map((n) => n.toLowerCase());
  const hits = RULES.filter(([needle]) => names.some((n) => n.includes(needle))).flatMap(([, assets]) => assets);
  const unique = hits.filter((a, i) => hits.findIndex((b) => b.id === a.id) === i);
  return (unique.length ? unique : [byId("plate_96"), byId("rack_15ml"), byId("tip_box")]).slice(0, 4);
}

/**
 * Labware search: the backend looks the query up on the web through Keenable
 * and returns up to 4 assets with their dimensions and source page. Throws
 * when the request fails, or when the lookup failed and nothing came back.
 */
export async function searchAssets(query: string): Promise<Asset[]> {
  const q = query.trim();
  if (!q) return [];
  const found = await api.labwareSearch(q);
  if (found.error && !found.assets.length) throw new Error(found.error);
  return found.assets;
}

/** The built-in labware with standard sizes from the backend's catalogue; the plain list when the backend is down. */
export async function catalogAssets(): Promise<Asset[]> {
  const catalog = await api.labwareCatalog().then((c) => c.assets).catch(() => []);
  return LABWARE.map((a) => {
    const hit = catalog.find((c) => c.id === a.id);
    return hit ? { ...a, note: hit.note, spec: hit.spec, source_url: hit.source_url } : a;
  });
}

const ROUND: LabwareSpec["kind"][] = ["tube", "dish", "beaker", "bottle"];

/** Outer size in whole millimetres, "128 × 85 × 14 mm" or "Ø 90 × 15 mm" for round labware; null without a spec. */
export function dims(asset: Asset): string | null {
  if (!asset.spec) return null;
  const [x, y, z] = asset.spec.size_m.map((m) => Math.round(m * 1000));
  return ROUND.includes(asset.spec.kind) ? `Ø ${x} × ${z} mm` : `${x} × ${y} × ${z} mm`;
}
