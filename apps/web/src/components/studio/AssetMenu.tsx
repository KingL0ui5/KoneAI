import { useEffect, useRef, useState, type FormEvent, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { LABWARE, catalogAssets, dims, searchAssets, suggestLabware, type Asset, type Suggestion } from "@/lib/assets";

type Placed = { key: number; asset: Asset; x: number; y: number };
/** Active drag: a new tile (no key) or an existing token (key), with the grab offset from its centre. */
type Drag = { asset: Asset; key?: number; dx: number; dy: number; x: number; y: number };
type Down = (e: ReactPointerEvent, asset: Asset, key?: number) => void;
type Bench = { instance_id: string; name: string; source_url: string | null };
type Props = {
  suggestFor: string[];
  /** The user's first description of the job; suggestions are drawn from the method it describes. */
  prompt?: string;
  /** What the suggestion step found for the job (labware and an arm), when it arrives. */
  onSuggestion?: (found: Suggestion) => void;
  /** Adds a piece with a size to the simulation: at the screen point it was dropped on, or anywhere free (null). */
  onImport?: (asset: Asset, at: { clientX: number; clientY: number } | null) => Promise<void> | void;
  imported?: Bench[];
  onRemove?: (instance_id: string) => void;
};

const surface = "rounded-[6px] bg-white/95 backdrop-blur shadow-[0_0_0_1px_rgb(12_33_38/0.08)]";
const clamp = (v: number, lo: number, hi: number) => Math.min(Math.max(v, lo), Math.max(lo, hi));
const range = (n: number) => Array.from({ length: n }, (_, i) => i);

const GLYPHS: Record<Asset["glyph"], ReactNode> = {
  arm: (
    <>
      <path d="M10 27h12M16 27v-9l10-9 9 6" />
      <path d="M35 12v6M38 13v4" className="stroke-accent" />
      {[[16, 18], [26, 9]].map(([x, y]) => <circle key={x} cx={x} cy={y} r="2" className="fill-white stroke-accent" />)}
    </>
  ),
  arm_long: (
    <>
      <path d="M4 27h10M9 27v-8l12-12 18 7" />
      <path d="M40 11v7M43 12v5" className="stroke-accent" />
      {[[9, 19], [21, 7]].map(([x, y]) => <circle key={x} cx={x} cy={y} r="2" className="fill-white stroke-accent" />)}
    </>
  ),
  gantry: (
    <>
      <path d="M7 28V6h34v22M4 28h6M38 28h6" />
      <path d="M22 6h7v8h-7zM25.5 14v8" className="stroke-accent" />
    </>
  ),
  mobile: (
    <>
      <rect x="9" y="15" width="26" height="9" rx="1.5" />
      <path d="M27 15V9l8-4" className="stroke-accent" />
      {[15, 29].map((x) => <circle key={x} cx={x} cy="26" r="3" className="fill-white" />)}
    </>
  ),
  plate: (
    <>
      <rect x="7" y="5" width="34" height="22" rx="2.5" />
      {range(24).map((i) => <circle key={i} cx={11.5 + (i % 6) * 5} cy={8.5 + Math.floor(i / 6) * 5} r="1" className="fill-accent stroke-none" />)}
    </>
  ),
  rack: (
    <>
      <path d="M6 12h36v12H6zM9 24v4M39 24v4" />
      {range(4).map((i) => <circle key={i} cx={12 + i * 8} cy="18" r="2.8" className="stroke-accent" />)}
    </>
  ),
  dish: (
    <>
      <ellipse cx="24" cy="13" rx="15" ry="5" />
      <ellipse cx="24" cy="13" rx="11" ry="3" className="stroke-accent" />
      <path d="M9 13v6c0 2.8 6.7 5 15 5s15-2.2 15-5v-6" />
    </>
  ),
  tips: (
    <>
      <path d="M9 9h30v18H9zM9 14h30" />
      {range(10).map((i) => <path key={i} d={`M${13 + (i % 5) * 5.5} ${17.5 + Math.floor(i / 5) * 4.5}v2`} className="stroke-accent" />)}
    </>
  ),
  beaker: (
    <>
      <path d="M14 5h20M16 5v19a3 3 0 0 0 3 3h10a3 3 0 0 0 3-3V5" />
      <path d="M16 15h16M21 20h4M21 11h3" className="stroke-accent" />
    </>
  ),
  bottle: (
    <>
      <path d="M20 4h8v5l5 5v11a2 2 0 0 1-2 2H17a2 2 0 0 1-2-2V14l5-5z" />
      <path d="M20 7h8M15 18h18" className="stroke-accent" />
    </>
  ),
  box: (
    <>
      <path d="M8 12h32v15H8zM6 8h36v4H6z" />
      <path d="M20 18h8" className="stroke-accent" />
    </>
  ),
};

const Glyph = ({ glyph, className = "h-14 w-full" }: { glyph: Asset["glyph"]; className?: string }) => (
  <svg viewBox="0 0 48 32" aria-hidden="true" className={`rounded-[3px] bg-ice fill-none stroke-ink ${className}`} strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round">
    {GLYPHS[glyph]}
  </svg>
);

const Tile = ({ asset, tag, onDown, onAdd, busy }: { asset: Asset; tag?: string; onDown?: Down; onAdd?: (asset: Asset) => void; busy?: boolean }) => (
  <div
    title={asset.note}
    aria-busy={busy || undefined}
    onPointerDown={onDown && ((e) => onDown(e, asset))}
    className="group relative cursor-grab touch-none select-none rounded-[3px] bg-white p-1 shadow-[0_0_0_1px_rgb(12_33_38/0.08)] hover:shadow-[0_0_0_1px_#0c9c8c] active:cursor-grabbing"
  >
    <Glyph glyph={asset.glyph} />
    {tag && <span className="label absolute left-2 top-2 rounded-[2px] bg-accent px-1 text-[8px] text-white">{tag}</span>}
    {busy && <span className="label absolute inset-x-1 top-1 grid h-14 place-items-center rounded-[3px] bg-white/80 text-[9px] text-accent">adding…</span>}
    {onAdd && asset.spec && !busy && (
      <button
        aria-label={`Add ${asset.name} to the bench`}
        onPointerDown={(e) => e.stopPropagation()}
        onClick={() => onAdd(asset)}
        className="absolute right-2 top-2 grid h-5 w-5 cursor-pointer place-items-center rounded-[3px] bg-ink text-[13px] leading-none text-white opacity-0 hover:bg-accent focus-visible:opacity-100 group-hover:opacity-100"
      >
        +
      </button>
    )}
    <p className="mt-1 truncate px-0.5 text-[12px] leading-tight">{asset.name}</p>
    {asset.spec && <p className="label truncate px-0.5 text-[8px] normal-case text-ink/50">{dims(asset)}</p>}
  </div>
);

const SIZE_TAG = { read: "size from web", partial: "size from web", default: "standard size" } as const;

const Token = ({ token, onDown, onRemove }: { token: Placed; onDown: Down; onRemove: () => void }) => (
  <div
    onPointerDown={(e) => onDown(e, token.asset, token.key)}
    style={{ left: token.x, top: token.y }}
    className="group pointer-events-auto absolute z-10 flex -translate-x-1/2 -translate-y-1/2 cursor-grab touch-none select-none items-center gap-2 rounded-[3px] bg-white/90 p-1 pr-2 outline-dashed outline-1 outline-accent active:cursor-grabbing"
  >
    <Glyph glyph={token.asset.glyph} className="h-11 w-[66px] shrink-0" />
    <div className="min-w-0">
      <p className="max-w-[120px] truncate text-[12px] leading-tight">{token.asset.name}</p>
      {token.asset.spec && <p className="label text-[8px] normal-case text-ink/50">{dims(token.asset)}</p>}
      <p className="label text-[8px] text-accent">
        {token.asset.source_url ? (
          <a href={token.asset.source_url} target="_blank" rel="noreferrer" onPointerDown={(e) => e.stopPropagation()} className="cursor-pointer underline underline-offset-2 hover:text-ink">
            {token.asset.spec ? SIZE_TAG[token.asset.spec.confidence] : "placeholder"}
          </a>
        ) : token.asset.spec ? SIZE_TAG[token.asset.spec.confidence] : "placeholder"}
      </p>
    </div>
    <button
      aria-label={`Remove ${token.asset.name}`}
      onPointerDown={(e) => e.stopPropagation()}
      onClick={onRemove}
      className="absolute -right-2 -top-2 grid h-4 w-4 place-items-center rounded-full bg-ink text-[11px] leading-none text-white opacity-0 hover:bg-accent focus-visible:opacity-100 group-hover:opacity-100"
    >
      ×
    </button>
  </div>
);

const Section = ({ title, aside, assets, firstTag, onDown, onAdd, busyId }: { title: string; aside?: string; assets: Asset[]; firstTag?: string; onDown: Down; onAdd?: (asset: Asset) => void; busyId?: string | null }) => (
  <section className="mt-4">
    <div className="flex items-baseline justify-between">
      <h3 className="label text-[10px] text-ink/70">{title}</h3>
      {aside && <span className="label text-[9px] text-accent">{aside}</span>}
    </div>
    <div className="mt-1.5 grid grid-cols-2 gap-1.5">
      {assets.map((a, i) => <Tile key={a.id} asset={a} tag={i === 0 ? firstTag : undefined} onDown={onDown} onAdd={onAdd} busy={!!a.spec && a.id === busyId} />)}
    </div>
  </section>
);

export default function AssetMenu({ suggestFor, prompt = "", onImport, imported = [], onRemove, onSuggestion }: Props) {
  const root = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const nextKey = useRef(1);
  const live = useRef<Drag | null>(null);
  const searchRun = useRef(0);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [results, setResults] = useState<Asset[] | null>(null);
  const [searchFailed, setSearchFailed] = useState(false);
  const [labware, setLabware] = useState<Asset[]>(LABWARE);
  const [tokens, setTokens] = useState<Placed[]>([]);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [failure, setFailure] = useState("");
  const importing = useRef(false);
  const importRef = useRef(onImport);
  importRef.current = onImport;
  const suggestionRef = useRef(onSuggestion);
  suggestionRef.current = onSuggestion;
  const [suggested, setSuggested] = useState<Asset[] | null>(null); // null while Keenable is being asked
  const suggestKey = `${prompt}|${suggestFor.join("|")}`;
  useEffect(() => {
    let alive = true;
    setSuggested(null);
    suggestLabware(prompt, suggestFor)
      .then((found) => {
        if (!alive) return;
        setSuggested(found.assets);
        suggestionRef.current?.(found);
      })
      .catch(() => alive && setSuggested([]));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [suggestKey]);
  const dragging = drag !== null;

  /** Pointer position relative to the root, less the grab offset; clamped so a token stays inside the container. */
  const locate = (e: { clientX: number; clientY: number }, d: Pick<Drag, "dx" | "dy">, bound: boolean) => {
    const r = root.current!.getBoundingClientRect();
    const x = e.clientX - r.left - d.dx;
    const y = e.clientY - r.top - d.dy;
    return bound ? { x: clamp(x, 80, r.width - 80), y: clamp(y, 30, r.height - 30) } : { x, y };
  };

  /** Adds the piece to the simulation; one at a time. A failure is shown at the top of the panel. */
  const add = async (asset: Asset, at: { clientX: number; clientY: number } | null) => {
    const run = importRef.current;
    if (!run || importing.current) return;
    importing.current = true;
    setFailure("");
    setBusyId(asset.id);
    try {
      await run(asset, at);
    } catch (e) {
      setFailure(e instanceof Error ? e.message : String(e));
      setOpen(true);
    } finally {
      importing.current = false;
      setBusyId(null);
    }
  };

  const onDown: Down = (e, asset, key) => {
    if (e.button !== 0) return;
    e.preventDefault();
    setFailure("");
    const token = tokens.find((t) => t.key === key);
    const at = locate(e, { dx: 0, dy: 0 }, false);
    setDrag((live.current = { asset, key, dx: token ? at.x - token.x : 0, dy: token ? at.y - token.y : 0, x: at.x, y: at.y }));
  };

  useEffect(() => {
    let alive = true;
    catalogAssets().then((assets) => alive && setLabware(assets));
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (!dragging) return;
    const move = (e: PointerEvent) => {
      const d = live.current;
      if (!d) return;
      const at = locate(e, d, d.key !== undefined);
      if (d.key !== undefined) setTokens((ts) => ts.map((t) => (t.key === d.key ? { ...t, ...at } : t)));
      setDrag((live.current = { ...d, ...at }));
    };
    const up = (e: PointerEvent) => {
      const d = live.current;
      const r = root.current!.getBoundingClientRect();
      const p = panel.current?.getBoundingClientRect();
      const within = (b: DOMRect) => e.clientX >= b.left && e.clientX <= b.right && e.clientY >= b.top && e.clientY <= b.bottom;
      // New tile: place it unless released over the panel or outside the container.
      if (d && d.key === undefined && e.type === "pointerup" && within(r) && !(p && within(p))) {
        // A piece with a size goes into the simulation, at the point of the table it was released over.
        if (d.asset.spec && importRef.current) {
          setDrag((live.current = null));
          return void add(d.asset, { clientX: e.clientX, clientY: e.clientY });
        }
        const placed = { key: nextKey.current++, asset: d.asset, ...locate(e, d, true) };
        setTokens((ts) => [...ts, placed]);
      }
      setDrag((live.current = null));
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
    };
  }, [dragging]);

  const search = async (e: FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    setFailure("");
    const run = ++searchRun.current;
    setSearching(true);
    const found = await searchAssets(query).catch(() => null);
    if (run !== searchRun.current) return;
    setResults(found ?? []);
    setSearchFailed(found === null);
    setSearching(false);
  };

  return (
    <div ref={root} className="pointer-events-none absolute inset-0 overflow-hidden">
      {tokens.map((t) => <Token key={t.key} token={t} onDown={onDown} onRemove={() => setTokens((ts) => ts.filter((o) => o.key !== t.key))} />)}

      {!open && (
        <button
          onClick={() => setOpen(true)}
          aria-label="Open asset menu"
          className={`${surface} pointer-events-auto absolute left-0 top-1/2 z-20 flex -translate-y-1/2 flex-col items-center gap-2 rounded-l-none px-1.5 py-3 text-ink hover:text-accent`}
        >
          <span aria-hidden="true" className="text-[13px] leading-none text-accent">+</span>
          <span className="label vertical-label rotate-180 text-[10px]">Assets</span>
        </button>
      )}

      {open && (
        <aside ref={panel} aria-label="Asset menu" className={`${surface} pointer-events-auto absolute bottom-[136px] left-3 top-[136px] z-20 flex w-[264px] flex-col`}>
          <header className="flex items-center justify-between border-b border-line px-3 py-2">
            <span className="label text-[10px] text-accent">Assets</span>
            <button onClick={() => setOpen(false)} aria-label="Close asset menu" className="grid h-5 w-5 place-items-center rounded-[3px] text-[14px] leading-none text-ink/60 hover:bg-ink/[0.06] hover:text-ink">
              ×
            </button>
          </header>
          {failure && <p role="alert" className="border-b border-line bg-accent/10 px-3 py-1.5 text-[11px] leading-snug text-accent">{failure}</p>}
          <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-3 pt-2.5">
            {imported.length > 0 && (
              <section className="mb-3">
                <h3 className="label text-[10px] text-ink/70">On the bench</h3>
                <ul className="mt-1.5 space-y-1">
                  {imported.map((piece) => (
                    <li key={piece.instance_id} className="flex items-center gap-2 rounded-[3px] bg-ice px-2 py-1">
                      <span className="min-w-0 flex-1 truncate text-[12px] leading-tight">{piece.name}</span>
                      {piece.source_url && (
                        <a href={piece.source_url} target="_blank" rel="noreferrer" className="label text-[8px] text-accent underline underline-offset-2 hover:text-ink">
                          source
                        </a>
                      )}
                      {onRemove && (
                        <button
                          aria-label={`Remove ${piece.name} from the bench`}
                          onClick={() => {
                            setFailure("");
                            onRemove(piece.instance_id);
                          }}
                          className="grid h-4 w-4 shrink-0 place-items-center rounded-full bg-ink text-[11px] leading-none text-white hover:bg-accent"
                        >
                          ×
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            )}
            <form onSubmit={search}>
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                aria-label="Search labware with Keenable"
                placeholder="Search labware with Keenable"
                className="h-8 w-full rounded-[3px] border border-line bg-white px-2 text-[12px] outline-none placeholder:text-ink/40 focus:border-accent"
              />
            </form>
            <p aria-live="polite" className="label mt-1 h-3 text-[9px] text-ink/50">{searching ? "searching…" : ""}</p>
            {results && (results.length ? <Section title="Search results" aside={results.every((a) => a.spec?.confidence === "default") ? "standard size" : "read by Keenable"} assets={results} onDown={onDown} onAdd={onImport && ((a) => void add(a, null))} busyId={busyId} /> : <p className="mt-3 text-[12px] text-ink/50">{searchFailed ? "Search is unavailable right now." : "No results."}</p>)}
            {suggested === null ? (
              <p className="label mt-4 text-[9px] text-ink/50">Finding labware for your method with Keenable…</p>
            ) : (
              suggested.length > 0 && <Section title="Suggested for your method" aside="found by Keenable" assets={suggested} onDown={onDown} onAdd={onImport && ((a) => void add(a, null))} busyId={busyId} />
            )}
            <Section title="Labware" assets={labware} onDown={onDown} onAdd={onImport && ((a) => void add(a, null))} busyId={busyId} />
          </div>
          <p className="label border-t border-line px-3 py-2 text-[9px] leading-relaxed text-ink/50">Every piece is added to the simulation at the size shown, with a link to the page it came from.</p>
        </aside>
      )}

      {drag && drag.key === undefined && (
        <div style={{ left: drag.x, top: drag.y }} className="absolute z-30 w-[116px] -translate-x-1/2 -translate-y-1/2 opacity-80">
          <Tile asset={drag.asset} />
        </div>
      )}
    </div>
  );
}
