import { useState } from "react";
import { Button } from "@/components/studio/Panels";
import { when } from "@/lib/api";
import { CATEGORY_IDS, num, type Category, type Product, type Protocol } from "@/lib/wetlab";

export type CatState = Category | { loading: true } | { error: string };

const TAB: Record<string, string> = { pipette: "Pipette", liquid_handler: "Pipetting robot", qpcr_instrument: "qPCR machine", robot_arm: "Robot arm" };
/** The three figures shown large on each card. "volume" is the smallest and largest volume as one range. */
const KEY: Record<string, string[]> = {
  pipette: ["volume", "systematic_error_pct", "price"],
  liquid_handler: ["volume", "systematic_error_pct", "deck_positions"],
  qpcr_instrument: ["wells", "max_ramp_rate_c_per_s", "temperature_uniformity_c"],
  robot_arm: ["reach_mm", "payload_kg", "repeatability_mm"],
};
const host = (url: string) => new URL(url).hostname.replace(/^www\./, "");
const big = (v: number) => (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString("en") : num(v));

/** A drawing of the kind of device. These are not photos of the products. */
function Picture({ id }: { id: string }) {
  const ink = { fill: "none", stroke: "#0c2126", strokeWidth: 2.2, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  const dots = (x0: number, y0: number, cols: number, rows: number, gap: number) =>
    Array.from({ length: cols * rows }).map((_, k) => <circle key={k} cx={x0 + (k % cols) * gap} cy={y0 + Math.floor(k / cols) * gap} r="2.1" fill={k % 5 === 0 ? "#0c9c8c" : "#9cc8f5"} />);
  return (
    <svg viewBox="0 0 200 130" className="h-36 w-auto" aria-hidden="true">
      {id === "pipette" && (
        <g transform="rotate(28 100 65)">
          <rect x="88" y="6" width="24" height="12" rx="4" {...ink} fill="#0c9c8c" />
          <rect x="94" y="18" width="12" height="10" {...ink} />
          <rect x="86" y="28" width="28" height="52" rx="8" {...ink} fill="#fff" />
          <rect x="92" y="38" width="16" height="14" rx="2" {...ink} fill="#e6f1fb" />
          <path d="M92 80h16l-4 26h-8z" {...ink} fill="#fff" />
          <path d="M97 106h6l-2 18h-2z" {...ink} fill="#c5f0e6" />
        </g>
      )}
      {id === "liquid_handler" && (
        <g>
          <rect x="24" y="14" width="152" height="104" rx="8" {...ink} fill="#fff" />
          <path d="M24 34h152" {...ink} />
          <rect x="86" y="28" width="26" height="30" rx="4" {...ink} fill="#0c9c8c" />
          <path d="M94 58v16M104 58v16" {...ink} />
          <rect x="38" y="80" width="56" height="28" rx="3" {...ink} fill="#f5f8f8" />
          {dots(45, 87, 7, 3, 7.4)}
          <rect x="106" y="80" width="56" height="28" rx="3" {...ink} fill="#f5f8f8" />
          {dots(113, 87, 7, 3, 7.4)}
        </g>
      )}
      {id === "qpcr_instrument" && (
        <g>
          <path d="M40 52l14-30h92l14 30" {...ink} fill="#e6f1fb" />
          <rect x="34" y="52" width="132" height="62" rx="8" {...ink} fill="#fff" />
          <rect x="48" y="64" width="46" height="24" rx="3" {...ink} fill="#0c9c8c" />
          <path d="M54 80c8-12 14 4 22-8s8 0 12-4" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
          {dots(110, 68, 6, 3, 8)}
          <path d="M48 100h104" {...ink} />
        </g>
      )}
      {id === "robot_arm" && (
        <g>
          <rect x="34" y="104" width="52" height="12" rx="3" {...ink} fill="#0c2126" />
          <path d="M60 104V78" {...ink} strokeWidth="9" />
          <path d="M60 78l42-40" {...ink} strokeWidth="9" />
          <path d="M102 38l44 20" {...ink} strokeWidth="9" />
          <circle cx="60" cy="78" r="8" {...ink} fill="#0c9c8c" />
          <circle cx="102" cy="38" r="8" {...ink} fill="#0c9c8c" />
          <circle cx="146" cy="58" r="7" {...ink} fill="#0c9c8c" />
          <path d="M146 65v20" {...ink} strokeWidth="6" />
          <path d="M143 85h6l-2 22h-2z" {...ink} fill="#c5f0e6" />
          <rect x="128" y="108" width="42" height="8" rx="2" {...ink} fill="#fff" />
        </g>
      )}
    </svg>
  );
}

/** One figure as a row: what it is on the left, the number large on the right. Unconfirmed numbers are grey. */
function Figure({ label, value, unit, ok, quote }: { label: string; value: string; unit: string; ok: boolean; quote?: string }) {
  const plusMinus = unit.startsWith("±");
  return (
    <div className="flex items-baseline justify-between gap-3 border-t border-line py-2.5" title={quote ? `“${quote}”` : undefined}>
      <span className="text-[13px] text-neutral-500">{label}</span>
      <span className="flex shrink-0 items-baseline gap-1.5">
        <span className={`font-mono text-[21px] leading-none tracking-tight ${ok ? "text-ink" : "text-neutral-300"}`}>
          {plusMinus && value !== "–" ? "±" : ""}
          {value}
        </span>
        <span className="text-[12px] text-neutral-500">{unit.replace(/^±\s*/, "")}</span>
        <span className={`inline-flex h-4 w-4 shrink-0 items-center justify-center self-center rounded-full text-[10px] ${ok ? "bg-mint text-ink" : "bg-neutral-100 text-neutral-400"}`} title={ok ? "Confirmed on the maker's page" : "Not confirmed on the page"}>
          {ok ? "✓" : "?"}
        </span>
      </span>
    </div>
  );
}

function ProductCard({ cat, p }: { cat: Category; p: Product }) {
  const label = (id: string) => (cat.fields.find((f) => f.id === id)?.label ?? id).replace(/ near .*/, "");
  const figure = (id: string) => {
    if (id === "volume") {
      const lo = p.specs.volume_min_ul;
      const hi = p.specs.volume_max_ul;
      const ok = lo?.evidence === "verified" && hi?.evidence === "verified";
      return <Figure key={id} label="Volume range" value={lo && hi ? `${num(lo.value)} – ${big(hi.value)}` : "–"} unit="µL" ok={ok} quote={hi?.quote} />;
    }
    const s = p.specs[id];
    const ok = s?.evidence === "verified";
    const unit = id === "price" ? (s?.condition.match(/^[A-Z]{3}\b/)?.[0] ?? "") : (cat.fields.find((f) => f.id === id)?.unit ?? "");
    return <Figure key={id} label={label(id)} value={s ? big(s.value) : "–"} unit={s ? unit : ""} ok={ok} quote={s?.quote} />;
  };
  const fit = {
    fits: ["Fits this protocol", "bg-mint text-ink"],
    does_not_fit: ["Does not fit", "bg-[#f7d4cf] text-[#7a1f14]"],
    unknown: ["Not enough confirmed figures", "bg-white/80 text-ink/60"],
  }[p.fit.status];
  const rest = cat.fields.filter((f) => p.specs[f.id]);
  return (
    <article className="flex flex-col overflow-hidden rounded-[6px] bg-white shadow-[0_0_0_1px_rgb(12_33_38/0.06)]">
      <div className="relative flex h-48 items-center justify-center bg-gradient-to-b from-ice via-white to-mint/60">
        <Picture id={cat.id} />
        <span className={`label absolute left-3 top-3 rounded-[3px] px-2 py-1 text-[9px] ${fit[1]}`}>{fit[0]}</span>
        <span className="label absolute right-3 top-3 max-w-[45%] truncate text-[9px] text-ink/45">{p.maker}</span>
      </div>
      <div className="flex flex-1 flex-col p-5">
        <h3 className="text-[19px] leading-tight tracking-tight text-ink">{p.name}</h3>
        <p className="mt-1.5 line-clamp-2 text-[13px] leading-snug text-ink/60">{p.fit.reasons[0] ?? p.why}</p>
        <div className="mt-4 border-b border-line">{KEY[cat.id].map(figure)}</div>
        <details className="mt-3">
          <summary className="label cursor-pointer text-[10px] text-neutral-500 hover:text-accent">All figures and quotes</summary>
          <ul className="mt-2 space-y-1.5 text-[12px]">
            {rest.map((f) => {
              const s = p.specs[f.id];
              const ok = s.evidence === "verified";
              return (
                <li key={f.id} className={ok ? "" : "text-neutral-400"}>
                  <span className="flex justify-between gap-2">
                    <span>{f.label}</span>
                    <span className="shrink-0 font-mono">
                      {big(s.value)} {f.unit !== "as stated" ? f.unit : ""} {ok ? "✓" : "(not confirmed)"}
                    </span>
                  </span>
                  {s.quote && <span className="line-clamp-2 block italic text-neutral-400">“{s.quote}”</span>}
                </li>
              );
            })}
          </ul>
        </details>
        <a href={p.url} target="_blank" rel="noopener" className="label mt-auto pt-4 text-[10px] text-accent hover:underline">
          Source: {host(p.url)} ↗
        </a>
      </div>
    </article>
  );
}

export default function HardwareStage({ protocol, cats, onSearch, onNext }: { protocol: Protocol; cats: Record<string, CatState>; onSearch: (refresh: boolean) => void; onNext: () => void }) {
  const [tab, setTab] = useState<string>(CATEGORY_IDS[0]);
  const any = Object.keys(cats).length > 0;
  const loading = Object.values(cats).some((c) => "loading" in c);
  const cat = cats[tab];
  return (
    <div className="mx-auto w-full max-w-[1180px] flex-1 p-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <span className="label text-accent">Hardware</span>
          <h2 className="mt-1 text-[24px] tracking-tight text-ink">What this protocol needs on the bench</h2>
          <p className="mt-1 max-w-[640px] text-[13px] leading-relaxed text-neutral-500">
            Keenable searches the makers' pages and Claude reads the figures. A figure only gets a ✓ if its quote is really on the page; the fit check uses ✓ figures only.
          </p>
        </div>
        <div className="flex gap-2">
          {any && (
            <Button quiet onClick={() => onSearch(true)} disabled={loading}>
              Search again
            </Button>
          )}
          <Button onClick={onNext}>Get the Protocol Pack</Button>
        </div>
      </header>

      {!any ? (
        <div className="lab-band mt-6 flex flex-col items-center rounded-[6px] px-6 py-16 text-center">
          <h3 className="text-[22px] tracking-tight">No hardware searched yet</h3>
          <p className="mt-2 max-w-md text-[14px] text-ink/60">
            The plan's smallest volume is {num(protocol.plan.totals.smallest_volume_ul)} µL. Search for pipettes, pipetting robots, qPCR machines and bench arms that can do it. It takes about a minute.
          </p>
          <div className="mt-6">
            <Button onClick={() => onSearch(false)}>Search the web for hardware</Button>
          </div>
        </div>
      ) : (
        <>
          <div className="mt-6 flex flex-wrap gap-1.5">
            {CATEGORY_IDS.map((id) => {
              const c = cats[id];
              const count = c && "products" in c ? String(c.products.length) : c && "loading" in c ? "…" : "–";
              return (
                <button key={id} onClick={() => setTab(id)} className={`label flex h-9 items-center gap-3 rounded-[3px] px-3.5 text-[10px] transition-colors ${tab === id ? "bg-ink text-white" : "bg-white text-ink/70 shadow-[0_0_0_1px_rgb(12_33_38/0.06)] hover:text-ink"}`}>
                  {TAB[id]} <span className={tab === id ? "text-white/50" : "text-neutral-400"}>{count}</span>
                </button>
              );
            })}
          </div>
          {!cat || "loading" in cat ? (
            <p className="mt-10 flex items-center justify-center gap-3 text-[14px] text-neutral-500">
              <span className="h-2 w-2 animate-pulse rounded-full bg-accent" /> Keenable is searching and Claude is reading the makers' pages…
            </p>
          ) : "error" in cat ? (
            <p className="mt-6 rounded-[3px] bg-[#f7d4cf] px-3 py-2 text-[13px] text-[#7a1f14]">{cat.error}</p>
          ) : (
            <>
              <p className="mt-4 text-[14px] text-ink/70">Needed: {cat.need}.</p>
              <div className="mt-4 grid gap-3 md:grid-cols-3">
                {cat.products.map((p) => (
                  <ProductCard key={p.name} cat={cat} p={p} />
                ))}
              </div>
              <p className="mt-4 text-[11px] leading-relaxed text-neutral-400">
                {cat.search_provider} searched “{cat.queries.join("” and “")}” · {when(cat.retrieved_at)} · {cat.evidence.verified} of {cat.evidence.numbers_found} figures confirmed. The pictures are drawings of the kind of device, not photos of the products.
              </p>
            </>
          )}
        </>
      )}
    </div>
  );
}
