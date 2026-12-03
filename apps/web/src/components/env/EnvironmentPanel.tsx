import { useState } from "react";
import { cm, kg, type BriefItem, type PaletteAsset } from "@/lib/api";
import { useEnv } from "@/lib/warehouse/store";
import { chip, Section, Source, Spinner } from "./ui";

export const ASSET_MIME = "application/x-kone-asset";

function NumberField({ label, value, unit, min, max, step, onChange }: { label: string; value: number; unit: string; min: number; max: number; step: number; onChange: (v: number) => void }) {
  return (
    <label className="flex items-center justify-between gap-3 text-sm">
      <span className="text-ink/70">{label}</span>
      <span className="flex items-center gap-1.5">
        <input
          type="number"
          defaultValue={value}
          key={value}
          min={min}
          max={max}
          step={step}
          onBlur={(e) => {
            const v = e.target.valueAsNumber;
            if (Number.isFinite(v) && v !== value) onChange(Math.min(max, Math.max(min, v)));
          }}
          onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
          className="w-20 rounded-[3px] border border-line bg-white px-2 py-1 text-right font-mono text-xs outline-none focus:border-accent/60"
        />
        <span className="w-6 font-mono text-[11px] text-ink/45">{unit}</span>
      </span>
    </label>
  );
}

const size = (i: { size_m: [number, number, number]; shape: string }) => (i.shape === "cylinder" ? `⌀${cm(i.size_m[0])} × ${cm(i.size_m[2])} cm` : `${i.size_m.map(cm).join(" × ")} cm`);

/** One line of the brief card: what the physics will use, and where each figure came from. */
function ItemCard({ item }: { item: BriefItem }) {
  const looking = useEnv((s) => s.looking.includes(item.item_id));
  const lookup = useEnv((s) => s.lookup);
  const ops = useEnv((s) => s.ops);
  const sizeFromPage = item.size_source === "keenable";
  return (
    <div className="rounded-[3px] bg-white p-3 shadow-[0_0_0_1px_rgb(7_9_16/0.06)]">
      <div className="flex items-start justify-between gap-2">
        <p className={`text-sm font-medium ${item.accepted ? "" : "text-ink/40 line-through"}`}>{item.name}</p>
        <div className="flex shrink-0 items-center gap-1">
          {[1, 2, 3, 4].map((n) => (
            <button key={n} title={`${n} in the cell`} onClick={() => item.count !== n && ops([{ op: "set_item", target: item.item_id, patch: { count: n } }])} className={chip(item.count === n)}>
              {n}
            </button>
          ))}
        </div>
      </div>

      <p className="mt-2 font-mono text-[11px] leading-relaxed text-ink/60">
        <span className="text-ink">{kg(item.mass_kg)}</span>
        {item.mass_estimated ? <span className="text-ink/45"> · estimated, not sourced</span> : item.source_url ? <>, <Source s={item} /></> : <span className="text-ink/45"> · from your prompt</span>}
      </p>
      <p className="font-mono text-[11px] leading-relaxed text-ink/60">
        <span className="text-ink">{size(item)}</span>
        {item.size_source === "prompt" ? <span className="text-ink/45"> · from your prompt</span> : sizeFromPage ? <span className="text-ink/45"> · same page</span> : <span className="text-ink/45"> · estimated, not sourced</span>}
      </p>

      {item.evidence && item.source_url && <p className="mt-2 line-clamp-3 border-l-2 border-line pl-2 text-[11px] italic text-ink/50">“{item.evidence}”</p>}
      {item.reject_reason && <p className="mt-2 text-[11px] text-accent">Left out: {item.reject_reason}</p>}
      {item.lookup_note && <p className="mt-2 text-[11px] text-ink/50">{item.lookup_status === "error" ? "Lookup failed: " : ""}{item.lookup_note}</p>}

      <div className="mt-2 flex items-center justify-between text-[11px] text-ink/45">
        {looking ? (
          <span>
            <Spinner /> Keenable is reading product pages…
          </span>
        ) : (
          <button onClick={() => lookup(item.item_id, true)} className="underline decoration-line underline-offset-2 hover:text-ink">
            {item.source_url ? "Wrong? Try another page" : "Look up with Keenable"}
          </button>
        )}
      </div>
    </div>
  );
}

function AssetCard({ asset, sub }: { asset: Pick<PaletteAsset, "asset_id" | "name" | "color" | "kind">; sub: React.ReactNode }) {
  const ops = useEnv((s) => s.ops);
  return (
    <div
      draggable
      onDragStart={(e) => {
        e.dataTransfer.setData(ASSET_MIME, asset.asset_id);
        e.dataTransfer.effectAllowed = "copy";
      }}
      className="group flex cursor-grab items-center gap-3 rounded-[3px] bg-white p-2 shadow-[0_0_0_1px_rgb(7_9_16/0.06)] transition hover:shadow-[0_0_0_1px_rgb(255_79_46/0.5)] active:cursor-grabbing"
    >
      <div className="h-8 w-8 shrink-0 rounded-[3px]" style={{ background: asset.color }} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm">{asset.name}</p>
        <p className="truncate font-mono text-[10px] text-ink/50">{sub}</p>
      </div>
      <button onClick={() => ops([{ op: "add_object", asset_id: asset.asset_id, pose: { pos: [0.9, -1.3, 0], quat: [1, 0, 0, 0] } }])} title="Add to the cell" className="px-1 text-lg leading-none text-ink/40 opacity-0 transition hover:text-ink group-hover:opacity-100">
        +
      </button>
    </div>
  );
}

function AssetSearch() {
  const addAsset = useEnv((s) => s.addAsset);
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<"item" | "fixture">("item");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      await addAsset(query.trim(), kind);
      setQuery("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-2 rounded-[3px] bg-white p-2 shadow-[0_0_0_1px_rgb(7_9_16/0.06)]">
      <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="e.g. euro pallet, 20 L paint bucket" className="w-full bg-transparent px-1 text-sm outline-none placeholder:text-ink/35" />
      <div className="flex items-center justify-between">
        <div className="flex gap-1">
          <button type="button" onClick={() => setKind("item")} className={chip(kind === "item")} title="The robot shelves it">
            robot moves it
          </button>
          <button type="button" onClick={() => setKind("fixture")} className={chip(kind === "fixture")} title="A fixed obstacle">
            fixed piece
          </button>
        </div>
        <button disabled={busy || !query.trim()} className="label rounded-[3px] bg-ink px-2.5 py-1.5 text-[10px] text-white hover:bg-accent disabled:bg-ink/30">
          {busy ? <Spinner /> : "Find"}
        </button>
      </div>
      {busy && <p className="text-[11px] text-ink/50">Keenable is finding its real size and weight…</p>}
      {error && <p className="text-[11px] text-accent">{error}</p>}
    </form>
  );
}

/** Stage 1: check what the AI understood, then arrange the cell. The robot is placed but switched off. */
export default function EnvironmentPanel() {
  const bundle = useEnv((s) => s.bundle)!;
  const ops = useEnv((s) => s.ops);
  const notice = useEnv((s) => s.notice);
  const { scene, robot } = bundle;
  const { brief } = scene;

  return (
    <>
      <Section title="Your prompt">
        <p className="text-sm leading-relaxed text-ink/80">{scene.prompt ? `“${scene.prompt}”` : <span className="text-ink/45">No prompt. Showing example items.</span>}</p>
      </Section>

      <Section title="What the robot will lift" aside={<span className="font-mono text-[10px] text-ink/40">count in cell</span>}>
        {brief.items.map((i) => (
          <ItemCard key={i.item_id} item={i} />
        ))}
        <p className="text-[11px] leading-relaxed text-ink/45">
          Sizes and weights come from product pages found by Keenable ({bundle.services.keenable}). They are the masses and shapes used in the physics. Check them against the quoted text.
        </p>
      </Section>

      <Section title="Add pieces to the cell">
        <p className="text-[11px] text-ink/45">Drag a piece into the yellow cell, or look one up to add it with its real dimensions.</p>
        {brief.items
          .filter((i) => i.accepted)
          .map((i) => (
            <AssetCard key={i.item_id} asset={{ asset_id: i.item_id, name: i.name, color: scene.objects.find((o) => o.asset_id === i.item_id)?.color ?? "#c9a26b", kind: "item" }} sub={`${size(i)} · ${kg(i.mass_kg)}`} />
          ))}
        {scene.assets.map((a) => (
          <AssetCard key={a.asset_id} asset={a} sub={<>{size(a)}{a.kind === "item" && ` · ${kg(a.mass_kg)}${a.mass_estimated ? " est." : ""}`} · <Source s={a} /></>} />
        ))}
        {bundle.builtin_assets.map((a) => (
          <AssetCard key={a.asset_id} asset={a} sub={`${size(a)} · built-in, fixed`} />
        ))}
        <AssetSearch />
        {notice && <p className="text-[11px] text-ink/60">{notice}</p>}
      </Section>

      <Section title="Robot">
        {Object.entries(robot.presets).map(([param, options]) => (
          <div key={param} className="flex items-center justify-between text-sm">
            <span className="text-ink/70">{param === "upper_arm_length" ? "Upper arm" : "Forearm"}</span>
            <div className="flex gap-1">
              {options.map((v) => (
                <button key={v} onClick={() => scene.robot.params[param] !== v && ops([{ op: "set_param", param, value: v }])} className={chip(scene.robot.params[param] === v)}>
                  {v.toFixed(1)} m
                </button>
              ))}
            </div>
          </div>
        ))}
        <p className="text-[11px] leading-relaxed text-ink/45">
          Fixed 5-axis arm with a vacuum cup. Reach {robot.reach_m} m, payload {robot.payload_kg} kg at these lengths. The payload follows from an assumed {robot.shoulder_torque_limit_nm} N·m shoulder limit; it is a design figure for the simulated arm, not a measured one.
        </p>
      </Section>

      <Section title="Warehouse">
        <NumberField label="Floor area" unit="m²" value={brief.floor_area_m2} min={100} max={20000} step={100} onChange={(v) => ops([{ op: "set_brief", patch: { floor_area_m2: v } }])} />
        <NumberField label="Aisles" unit="" value={brief.aisles} min={1} max={20} step={1} onChange={(v) => ops([{ op: "set_brief", patch: { aisles: Math.round(v) } }])} />
        <ul className="space-y-0.5 text-[11px] text-ink/45">
          {brief.assumptions.map((a) => (
            <li key={a}>· {a}</li>
          ))}
          <li>· prompt read by {brief.parsed_by === "llm" ? "a language model" : "built-in rules (no language model key set)"}</li>
        </ul>
      </Section>
    </>
  );
}
