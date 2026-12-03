import { useState } from "react";
import { BUILTIN_ASSETS } from "@/lib/scene/library";
import { useSim } from "@/lib/scene/store";
import type { PaletteAsset } from "@/lib/scene/types";
import { ASSET_MIME } from "./Viewport";

function AssetCard({ asset }: { asset: PaletteAsset }) {
  const addFromAsset = useSim((s) => s.addFromAsset);
  return (
    <div
      draggable
      onDragStart={(e) => {
        e.dataTransfer.setData(ASSET_MIME, asset.key);
        e.dataTransfer.effectAllowed = "copy";
      }}
      className="group flex cursor-grab items-center gap-3 rounded-xl border border-black/5 bg-neutral-50 p-2 transition hover:border-accent/50 active:cursor-grabbing"
    >
      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-sm font-semibold text-white" style={{ background: asset.color }}>
        {asset.kind === "robot" ? "R" : asset.name[0]}
      </div>
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm">{asset.name}</div>
        <div className="truncate text-[11px] text-neutral-500">{asset.description}</div>
      </div>
      <button onClick={() => addFromAsset(asset)} className="rounded-md px-2 text-lg leading-none text-neutral-500 opacity-0 transition hover:text-neutral-900 group-hover:opacity-100" title="Add to scene">
        +
      </button>
    </div>
  );
}

function Section({ title, assets }: { title: string; assets: PaletteAsset[] }) {
  if (!assets.length) return null;
  return (
    <section className="space-y-1.5">
      <h3 className="px-1 text-[11px] font-medium uppercase tracking-wider text-neutral-500">{title}</h3>
      {assets.map((a) => (
        <AssetCard key={a.key} asset={a} />
      ))}
    </section>
  );
}

export default function AssetPalette() {
  const { generatedAssets, addGeneratedAsset } = useSim();
  const [query, setQuery] = useState("");
  const [genPrompt, setGenPrompt] = useState("");
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const match = (a: PaletteAsset) => `${a.name} ${a.description}`.toLowerCase().includes(query.toLowerCase());
  const all = [...generatedAssets, ...BUILTIN_ASSETS].filter(match);

  const generate = async () => {
    if (!genPrompt.trim() || generating) return;
    setGenerating(true);
    setError(null);
    try {
      const res = await fetch("/api/assets/generate", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prompt: genPrompt }) });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error);
      addGeneratedAsset({ ...data, kind: "prop", key: `gen:${crypto.randomUUID()}` });
      setGenPrompt("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Generation failed");
    } finally {
      setGenerating(false);
    }
  };

  return (
    <aside className="flex h-full flex-col border-r border-black/10 bg-white">
      <div className="space-y-2 border-b border-black/10 p-3">
        <h2 className="text-sm font-medium">Assets</h2>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            generate();
          }}
          className="flex gap-1.5"
        >
          <input value={genPrompt} onChange={(e) => setGenPrompt(e.target.value)} placeholder="Generate: a shelf with 3 levels" className="min-w-0 flex-1 rounded-lg border border-black/10 bg-neutral-50 px-2.5 py-1.5 text-xs outline-none focus:border-accent/60" />
          <button disabled={generating || !genPrompt.trim()} className="rounded-lg bg-neutral-900 px-2.5 text-xs font-medium text-white disabled:opacity-40">
            {generating ? "…" : "Generate"}
          </button>
        </form>
        {error && <p className="text-[11px] text-red-600">{error}</p>}
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Filter assets" className="w-full rounded-lg border border-black/10 bg-transparent px-2.5 py-1.5 text-xs outline-none focus:border-black/30" />
      </div>
      <div className="flex-1 space-y-4 overflow-y-auto p-3">
        <Section title="Generated" assets={all.filter((a) => a.key.startsWith("gen:"))} />
        <Section title="Robots" assets={all.filter((a) => a.kind === "robot")} />
        <Section title="Props" assets={all.filter((a) => a.key.startsWith("prop:"))} />
        {!all.length && <p className="px-1 text-xs text-neutral-500">No assets match “{query}”.</p>}
      </div>
      <p className="border-t border-black/10 p-3 text-[11px] text-neutral-500">Drag onto the scene or hover and press +</p>
    </aside>
  );
}
