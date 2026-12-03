/** Client for the wet-lab flow: find a protocol (Keenable), read it (Claude), shortlist hardware, buy the pack (Creem). */
import { API_URL } from "./api";

export type Evidence = "verified" | "quote_not_found" | "number_not_in_quote" | "no_quote" | "page_not_read";
export type FoundSource = { title: string; url: string; site: string; snippet: string; kind: string; found_by: string; published_at?: string | null };
export type Found = { request: string; queries: string[]; written_by: string; results: FoundSource[]; search_provider: string; retrieved_at: string };
export type Component = { name: string; role: string; volume_ul: number | null; final_concentration: string; quote: string; evidence: Evidence };
export type CycleStep = { name: string; temp_c: number | null; time_s: number | null; cycles: number | null; quote: string; evidence: Evidence };
export type Well = { role: "standard" | "no_template_control" | "unknown"; sample: string; relative_concentration: number | null; xy_mm: [number, number] };
export type PlanStep = { n: number; phase: string; volume_ul: number; from: { labware: string; well: string }; to: { labware: string; well: string }; new_tip: boolean; mix_after?: { cycles: number; volume_ul: number }; note?: string };
export type Plan = {
  reaction: { total_volume_ul: number; master_mix_volume_ul: number; template_volume_ul: number; master_mix_to_prepare_ul: number };
  dilution_series: { points: number; dilution_factor: number; transfer_ul: number; diluent_ul: number; volume_per_point_ul: number };
  wells: Record<string, Well>;
  steps: PlanStep[];
  totals: { transfers: number; tips: number; wells: number; volumes_ul: number[]; smallest_volume_ul: number; largest_volume_ul: number };
  robot_demo: { phase: string; steps: number[]; why: string };
  assumptions: string[];
};
export type Protocol = {
  protocol_id: string;
  title: string;
  is_qpcr: boolean;
  assay: string;
  chemistry: string;
  summary: string;
  source: { kind: string; url: string | null; title: string; retrieved_at: string; read_by?: string };
  reaction_volume_ul: number | null;
  components: Component[];
  cycling: CycleStep[];
  standard_curve: { stated: boolean; points: number | null; dilution_factor: number | null; quote: string; evidence: Evidence };
  not_stated: string[];
  evidence: { numbers_quoted: number; verified: number; rule: string };
  read_by: string;
  plan: Plan;
};
export type Spec = { value: number; unit: string; condition: string; quote: string; source_url: string; evidence: Evidence };
export type Fit = { status: "fits" | "does_not_fit" | "unknown"; reasons: string[]; modelled_effect?: { standard: string; concentration_error_pct: number; cq_shift_cycles: number; from_systematic_error_pct: number; stated_for?: string; note: string } };
export type Product = { name: string; maker: string; why: string; url: string; pages_read: { url: string; title: string; site: string }[]; specs: Record<string, Spec>; notes: string[]; fit: Fit };
export type Category = { id: string; label: string; need: string; fields: { id: string; label: string; unit: string }[]; queries: string[]; results_seen: number; products: Product[]; evidence: { numbers_found: number; verified: number }; retrieved_at: string; search_provider: string };
export type Shortlist = { categories: Category[]; retrieved_at: string | null; evidence: { numbers_found: number; verified: number; products: number } };
export type Bundle = { protocol: Protocol; shortlist: Shortlist; saved_example?: boolean };
export type PipettingRun = {
  controller: string;
  params: { speed_mm_s: number; labware_offset_mm: [number, number]; repeatability_mm: number; systematic_pct: number; random_pct: number };
  duration_s: number;
  steps_run: number;
  tips_used: number;
  metrics: { transfer_points: number; missed: number; mean_xy_error_mm: number; max_xy_error_mm: number };
  standards: { standard: string; nominal: number; simulated: number; error_pct: number; cq_shift_cycles: number | null }[];
  events: { t: number; step: number; kind: "pick_tip" | "drop_tip" | "aspirate" | "dispense"; at: string; xy_error_mm: number; ok: boolean }[];
  trajectory: [number, number, number, number, number][];
  layout: {
    deck_mm: [number, number];
    tips: [number, number][];
    tubes: { name: string; xy: [number, number] }[];
    strip: { name: string; xy: [number, number] }[];
    plate: { corner: [number, number]; size: [number, number]; wells: { name: string; role: string; xy: [number, number] }[] };
    trash: [number, number];
  };
  notes: string[];
};
export type PackQuote = { quote_id: string; price_cents: number; currency: string; evidence_sha256: string; evidence: { numbers_found: number; verified: number; products: number; protocol_numbers_verified: number }; expires_at: string };
export type PackCheckout = { order_id: string; mode: string; checkout_url: string; note?: string };
export type PackOrder = { order_id: string; status: string; evidence_sha256: string; payment: { status: string; proof?: string; paid_at?: string }; download_url: string | null };

async function call<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(API_URL + path, body === undefined ? undefined : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!res.ok) {
    const detail = await res.json().then((d) => d.detail).catch(() => null);
    throw new Error(typeof detail === "string" ? detail : `Request failed (${res.status})`);
  }
  return res.json();
}

export const CATEGORY_IDS = ["pipette", "liquid_handler", "qpcr_instrument", "robot_arm"] as const;

export const wetlab = {
  find: (request: string) => call<Found>("/api/protocol/find", { request }),
  read: (source: { url?: string; text?: string; title?: string }) => call<Bundle>("/api/protocol/read", source),
  demo: () => call<Bundle>("/api/protocol/demo"),
  get: (id: string) => call<Bundle>(`/api/protocol/${id}`),
  hardware: (id: string, category: string, refresh = false) => call<Category>(`/api/protocol/${id}/hardware`, { category, refresh }),
  simulate: (id: string, params: { labware_offset_mm?: [number, number]; systematic_pct?: number; random_pct?: number; repeatability_mm?: number; speed_mm_s?: number; phases?: string[] }) =>
    call<PipettingRun>(`/api/protocol/${id}/simulate`, params),
  quote: (id: string) => call<PackQuote>(`/api/protocol/${id}/quote`, {}),
  checkout: (quote_id: string, account: string) => call<PackCheckout>("/api/protocol/checkout", { quote_id, account }),
  order: (order_id: string) => call<PackOrder>(`/api/protocol/orders/${order_id}`),
};

/** The saved standard protocol is served by its own route; every other protocol by its id. */
export const loadBundle = (id: string) => (id === "p_demo_qpcr" ? wetlab.demo() : wetlab.get(id));
/** What the arm in the 3D studio handles for a qPCR run: the plate and the tube rack. */
export const STUDIO_PROMPT = "We move 96-well plates (12.8×8.5×1.4 cm) and 1.5 mL tube racks (9×6×4 cm) from the bench into a carrier in a 30 m² lab";
/** A protocol's studio uses the protocol id as its simulation id, so the two stay linked. `stage` is "", "/train", "/live" or "/pack". */
export const studioPath = (protocolId: string, stage = "") => `/studio/${protocolId.replace(/[^A-Za-z0-9_-]/g, "").slice(0, 30)}${stage}`;
export const studioUrl = (protocolId: string) => `${studioPath(protocolId)}?prompt=${encodeURIComponent(STUDIO_PROMPT)}`;

export const isUrl = (s: string) => /^https?:\/\/\S+$/.test(s.trim());
/** A pasted protocol rather than a search request: long, or already full of volumes. */
export const isProtocolText = (s: string) => s.length > 400 || (s.match(/\d\s*(?:µl|μl|ul)\b/gi) ?? []).length >= 2;
export const num = (v: number | null | undefined) => (v === null || v === undefined ? "–" : String(Math.round(v * 1000) / 1000));
