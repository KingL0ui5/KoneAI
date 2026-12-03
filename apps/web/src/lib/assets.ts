export type AssetKind = "robot" | "labware";
export type Asset = {
  id: string;
  kind: AssetKind;
  name: string;
  note: string;
  glyph: "arm" | "arm_long" | "gantry" | "mobile" | "plate" | "rack" | "dish" | "tips" | "beaker" | "bottle" | "box";
  placeholder: true;
  source_url?: string;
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
 * PLACEHOLDER for the Keenable-powered search. Replace the body with a call to
 * the backend's Keenable lookup; the returned shape stays the same. Until then
 * no source_url or dimensions are returned, because none are known.
 */
export async function searchAssets(query: string): Promise<Asset[]> {
  const q = query.trim();
  if (!q) return [];
  await new Promise((resolve) => setTimeout(resolve, 600));
  const slug = q.toLowerCase().replace(/[^a-z0-9]+/g, "_");
  return [q, `${q} rack`, `${q} holder`].map((name, i) => asset("labware", `search_${slug}_${i}`, name, "Search placeholder", i === 1 ? "rack" : "box"));
}
