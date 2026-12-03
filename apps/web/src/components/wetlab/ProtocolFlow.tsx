import { useEffect, useState, type ReactNode } from "react";
import { accountId, api, API_URL, money, when, type Config } from "@/lib/api";
import SimCard from "@/components/wetlab/SimCard";
import {
  CATEGORY_IDS,
  isProtocolText,
  isUrl,
  num,
  wetlab,
  type Bundle,
  type Category,
  type Evidence,
  type Found,
  type PackOrder,
  type PackQuote,
  type Plan,
  type Product,
  type Protocol,
} from "@/lib/wetlab";

const EXAMPLES = [
  "SYBR Green qPCR with a 10-fold standard curve to measure primer efficiency",
  "TaqMan probe qPCR for gene expression, 20 µL reactions in a 96-well plate",
  "RT-qPCR of GAPDH with Luna Universal qPCR Master Mix",
];
const WHY: Record<Evidence, string> = {
  verified: "Confirmed: our code found this text in the source",
  quote_not_found: "Not confirmed: the quoted text was not found in the source",
  number_not_in_quote: "Not confirmed: the number could not be read in the quoted text",
  no_quote: "Not confirmed: no source text was given for it",
  page_not_read: "Not confirmed: that page could not be read",
};
const ROWS = "ABCDEFGH".split("");
type CatState = Category | { loading: true } | { error: string };

function Mark({ evidence, quote, url }: { evidence: Evidence; quote?: string; url?: string | null }) {
  const title = `${WHY[evidence]}${quote ? `\n“${quote}”` : ""}`;
  const cls = evidence === "verified" ? "bg-mint text-ink" : "bg-neutral-200 text-neutral-500";
  const body = evidence === "verified" ? "✓" : "?";
  return url ? (
    <a href={url} target="_blank" rel="noreferrer" title={title} className={`inline-flex h-4 w-4 items-center justify-center rounded-full text-[10px] ${cls}`}>
      {body}
    </a>
  ) : (
    <span title={title} className={`inline-flex h-4 w-4 cursor-help items-center justify-center rounded-full text-[10px] ${cls}`}>
      {body}
    </span>
  );
}

function Card({ step, title, aside, children }: { step: string; title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="rounded-[6px] bg-white p-5 shadow-[0_0_0_1px_var(--color-line)] md:p-7">
      <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="label text-[10px] text-accent">{step}</div>
          <h2 className="mt-1 text-[22px] font-medium tracking-tight">{title}</h2>
        </div>
        {aside}
      </div>
      {children}
    </section>
  );
}

function PlateMap({ plan }: { plan: Plan }) {
  const points = plan.dilution_series.points;
  return (
    <div>
      <div className="inline-block rounded-[6px] bg-paper p-3 shadow-[inset_0_0_0_1px_var(--color-line)]">
        <div className="grid grid-cols-[14px_repeat(12,22px)] gap-[3px] text-center font-mono text-[9px] text-neutral-400">
          <span />
          {Array.from({ length: 12 }, (_, c) => (
            <span key={c}>{c + 1}</span>
          ))}
          {ROWS.map((r) => [
            <span key={r} className="self-center">
              {r}
            </span>,
            ...Array.from({ length: 12 }, (_, c) => {
              const w = plan.wells[`${r}${c + 1}`];
              const idx = w?.role === "standard" ? Number(w.sample.slice(1)) : 0;
              const style = w?.role === "standard" ? { backgroundColor: `rgb(12 156 140 / ${1 - ((idx - 1) / Math.max(points, 1)) * 0.85})` } : undefined;
              const cls = !w ? "bg-white shadow-[inset_0_0_0_1px_var(--color-line)]" : w.role === "unknown" ? "bg-sky" : w.role === "no_template_control" ? "bg-white shadow-[inset_0_0_0_1.5px_var(--color-ink)]" : "";
              return <span key={`${r}${c}`} title={w ? `${r}${c + 1}: ${w.sample}` : `${r}${c + 1}: empty`} style={style} className={`h-[22px] w-[22px] rounded-full ${cls}`} />;
            }),
          ])}
        </div>
      </div>
      <div className="label mt-3 flex flex-wrap gap-4 text-[10px] text-neutral-500">
        <span className="flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-full bg-accent" /> Standards S1–S{points} (darker = more concentrated)
        </span>
        <span className="flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-full bg-sky" /> Unknown samples
        </span>
        <span className="flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-full bg-white shadow-[inset_0_0_0_1.5px_var(--color-ink)]" /> No-template control
        </span>
      </div>
    </div>
  );
}

function ProtocolCard({ protocol }: { protocol: Protocol }) {
  const plan = protocol.plan;
  const d = plan.dilution_series;
  const th = "label border-b border-line px-2 py-1.5 text-left text-[10px] font-normal text-neutral-400";
  const td = "border-b border-line/60 px-2 py-1.5 align-top";
  return (
    <Card
      step="Step 2 · Claude reads, code checks"
      title={protocol.title}
      aside={
        <span className="label rounded-[3px] bg-mint px-2.5 py-1.5 text-[10px]">
          {protocol.evidence.verified} of {protocol.evidence.numbers_quoted} numbers confirmed in the source
        </span>
      }
    >
      <p className="max-w-[760px] text-[15px] leading-relaxed text-ink/80">{protocol.summary}</p>
      <p className="mt-2 text-[13px] text-neutral-500">
        Source:{" "}
        {protocol.source.url ? (
          <a className="text-accent underline" href={protocol.source.url} target="_blank" rel="noreferrer">
            {protocol.source.title || protocol.source.url}
          </a>
        ) : (
          "text you pasted"
        )}{" "}
        · {protocol.source.read_by ? `read by ${protocol.source.read_by}, ` : ""}recorded by {protocol.read_by} · {when(protocol.source.retrieved_at)}
      </p>
      {!protocol.is_qpcr && <p className="mt-3 rounded-[3px] bg-ice px-3 py-2 text-[13px]">This source does not look like a qPCR protocol. The plan below uses our defaults.</p>}

      <div className="mt-6 grid gap-8 lg:grid-cols-2">
        <div>
          <h3 className="label mb-2 text-[10px] text-neutral-500">One reaction ({num(protocol.reaction_volume_ul ?? plan.reaction.total_volume_ul)} µL)</h3>
          <table className="w-full text-[13px]">
            <thead>
              <tr>
                <th className={th}>Component</th>
                <th className={th}>µL</th>
                <th className={th}>Final</th>
                <th className={th} />
              </tr>
            </thead>
            <tbody>
              {protocol.components.map((c, i) => (
                <tr key={i} className={c.evidence === "verified" ? "" : "text-neutral-400"}>
                  <td className={td}>{c.name}</td>
                  <td className={`${td} font-mono`}>{num(c.volume_ul)}</td>
                  <td className={td}>{c.final_concentration || "–"}</td>
                  <td className={td}>
                    <Mark evidence={c.evidence} quote={c.quote} url={protocol.source.url} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <h3 className="label mb-2 mt-6 text-[10px] text-neutral-500">Cycling</h3>
          <table className="w-full text-[13px]">
            <thead>
              <tr>
                <th className={th}>Step</th>
                <th className={th}>°C</th>
                <th className={th}>Seconds</th>
                <th className={th}>Cycles</th>
                <th className={th} />
              </tr>
            </thead>
            <tbody>
              {protocol.cycling.map((s, i) => (
                <tr key={i} className={s.evidence === "verified" ? "" : "text-neutral-400"}>
                  <td className={td}>{s.name}</td>
                  <td className={`${td} font-mono`}>{num(s.temp_c)}</td>
                  <td className={`${td} font-mono`}>{num(s.time_s)}</td>
                  <td className={`${td} font-mono`}>{num(s.cycles)}</td>
                  <td className={td}>
                    <Mark evidence={s.evidence} quote={s.quote} url={protocol.source.url} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div>
          <h3 className="label mb-2 text-[10px] text-neutral-500">Plate map, planned by code</h3>
          <PlateMap plan={plan} />
          <dl className="mt-5 grid grid-cols-3 gap-3 text-[13px]">
            {[
              ["Transfers", plan.totals.transfers],
              ["Tips", plan.totals.tips],
              ["Smallest volume", `${num(plan.totals.smallest_volume_ul)} µL`],
            ].map(([k, v]) => (
              <div key={k} className="rounded-[3px] bg-paper px-3 py-2">
                <dt className="label text-[9px] text-neutral-400">{k}</dt>
                <dd className="mt-0.5 font-mono text-[15px]">{v}</dd>
              </div>
            ))}
          </dl>
        </div>
      </div>

      <div className="lab-band mt-7 rounded-[6px] p-5">
        <div className="label text-[10px] text-accent">Robot demo: the dilution series</div>
        <p className="mt-1 max-w-[720px] text-[14px] text-ink/80">
          {num(d.transfer_ul)} µL into {num(d.diluent_ul)} µL, mixed, {d.points - 1} times in a row ({num(d.dilution_factor)}-fold each). {plan.robot_demo.why}
        </p>
        <div className="mt-4 flex flex-wrap items-center gap-1.5">
          {Array.from({ length: d.points }, (_, i) => (
            <div key={i} className="flex items-center gap-1.5">
              <div className="flex h-12 w-12 flex-col items-center justify-center rounded-full text-[10px]" style={{ backgroundColor: `rgb(12 156 140 / ${1 - (i / d.points) * 0.85})`, color: i < d.points / 2 ? "white" : "var(--color-ink)" }}>
                <b className="font-mono">S{i + 1}</b>
                <span className="font-mono text-[8px]">{i === 0 ? "1" : `1/${num(d.dilution_factor ** i)}`}</span>
              </div>
              {i < d.points - 1 && <span className="font-mono text-[10px] text-neutral-500">{num(d.transfer_ul)} µL →</span>}
            </div>
          ))}
        </div>
      </div>

      {(protocol.not_stated.length > 0 || plan.assumptions.length > 0) && (
        <div className="mt-6 grid gap-6 text-[13px] md:grid-cols-2">
          <div>
            <h3 className="label mb-2 text-[10px] text-neutral-500">The source does not say</h3>
            <ul className="list-disc space-y-1 pl-4 text-ink/75">
              {protocol.not_stated.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ul>
          </div>
          <div>
            <h3 className="label mb-2 text-[10px] text-neutral-500">So the plan assumes</h3>
            <ul className="list-disc space-y-1 pl-4 text-ink/75">
              {plan.assumptions.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </Card>
  );
}

const FIT_STYLE = { fits: "bg-mint text-ink", does_not_fit: "bg-[#f7d4cf] text-[#7a1f14]", unknown: "bg-neutral-200 text-neutral-600" } as const;
const FIT_LABEL = { fits: "Fits", does_not_fit: "Does not fit", unknown: "Cannot check" } as const;

function CategoryTable({ cat }: { cat: Category }) {
  const cell = "border-b border-line/60 px-3 py-2 align-top";
  const effect = cat.products.some((p) => p.fit.modelled_effect);
  const specCell = (p: Product, f: Category["fields"][number]) => {
    const s = p.specs[f.id];
    if (!s) return <span className="text-neutral-300">not stated</span>;
    const unit = f.unit === "as stated" ? "" : f.unit.replace("± ", "");
    return (
      <span className={s.evidence === "verified" ? "" : "text-neutral-400"}>
        <span className="font-mono">
          {f.unit.startsWith("±") ? "±" : ""}
          {num(s.value)}
          {unit ? ` ${unit}` : ""}
        </span>{" "}
        <Mark evidence={s.evidence} quote={s.quote} url={s.source_url} />
        {s.condition && <span className="block text-[11px] leading-snug text-neutral-400">{s.condition}</span>}
      </span>
    );
  };
  return (
    <div className="mt-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-[17px] font-medium">{cat.label}</h3>
        <span className="label text-[10px] text-neutral-400">
          {cat.evidence.verified} of {cat.evidence.numbers_found} figures confirmed · {cat.results_seen} search results read
        </span>
      </div>
      <p className="text-[13px] text-neutral-500">Needed: {cat.need}.</p>
      {cat.products.length === 0 ? (
        <p className="mt-3 text-[13px] text-neutral-500">No product could be picked from the search results.</p>
      ) : (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[640px] text-[13px]">
            <thead>
              <tr>
                <th className="w-[190px] border-b border-line px-3 py-2" />
                {cat.products.map((p) => (
                  <th key={p.name} className="border-b border-line px-3 py-2 text-left align-bottom font-medium">
                    <a href={p.url} target="_blank" rel="noreferrer" className="hover:text-accent">
                      {p.name} ↗
                    </a>
                    <span className="block text-[11px] font-normal text-neutral-400">{p.pages_read.map((x) => x.site).filter((v, i, a) => a.indexOf(v) === i).join(", ")}</span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr>
                <td className={`${cell} label text-[10px] text-neutral-500`}>Fit for this protocol</td>
                {cat.products.map((p) => (
                  <td key={p.name} className={cell}>
                    <span className={`label rounded-[3px] px-2 py-1 text-[10px] ${FIT_STYLE[p.fit.status]}`}>{FIT_LABEL[p.fit.status]}</span>
                    {p.fit.reasons.map((r) => (
                      <span key={r} className="mt-1 block text-[12px] leading-snug text-ink/70">
                        {r}
                      </span>
                    ))}
                  </td>
                ))}
              </tr>
              {cat.fields.map((f) => (
                <tr key={f.id}>
                  <td className={`${cell} text-neutral-500`}>{f.label}</td>
                  {cat.products.map((p) => (
                    <td key={p.name} className={cell}>
                      {specCell(p, f)}
                    </td>
                  ))}
                </tr>
              ))}
              {effect && (
                <tr>
                  <td className={`${cell} text-neutral-500`}>
                    Effect on your last standard
                    <span className="block text-[11px] text-neutral-400">calculated by us from the maker's stated error, not measured</span>
                  </td>
                  {cat.products.map((p) => {
                    const m = p.fit.modelled_effect;
                    return (
                      <td key={p.name} className={cell}>
                        {m ? (
                          <span title={m.note}>
                            <span className="font-mono">up to +{num(m.concentration_error_pct)}%</span>
                            <span className="block text-[11px] text-neutral-400">
                              {m.standard}, about {num(Math.abs(m.cq_shift_cycles))} cycles{m.stated_for ? `; error stated ${m.stated_for}` : ""}
                            </span>
                          </span>
                        ) : (
                          <span className="text-neutral-300">no confirmed error figure</span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      <p className="mt-2 text-[11px] text-neutral-400">
        {cat.search_provider} searched: {cat.queries.join(" · ")} · {when(cat.retrieved_at)}
      </p>
    </div>
  );
}

export default function ProtocolFlow() {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<"find" | "read" | "quote" | "pay" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [found, setFound] = useState<Found | null>(null);
  const [bundle, setBundle] = useState<Bundle | null>(null);
  const [cats, setCats] = useState<Record<string, CatState>>({});
  const [quote, setQuote] = useState<PackQuote | null>(null);
  const [order, setOrder] = useState<PackOrder | null>(null);
  const [config, setConfig] = useState<Config | null>(null);

  const show = (b: Bundle) => {
    setBundle(b);
    setCats(Object.fromEntries(b.shortlist.categories.map((c) => [c.id, c])));
    setQuote(null);
    window.history.replaceState(null, "", `/protocol?id=${b.protocol.protocol_id}`);
  };
  const run = async <T,>(what: typeof busy, job: () => Promise<T>): Promise<T | undefined> => {
    setBusy(what);
    setError(null);
    try {
      return await job();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    api.config().then(setConfig).catch(() => setError(`The backend at ${API_URL} is not answering.`));
    const id = q.get("id");
    if (id) (id === "p_demo_qpcr" ? wetlab.demo() : wetlab.get(id)).then((b) => { setBundle(b); setCats(Object.fromEntries(b.shortlist.categories.map((c) => [c.id, c]))); }).catch(() => undefined);
    const orderId = q.get("order");
    if (!orderId) return;
    let tries = 0;
    let timer: ReturnType<typeof setTimeout>;
    const poll = () =>
      wetlab.order(orderId).then((o) => {
        setOrder(o);
        if (o.status === "awaiting_payment" && tries++ < 30) timer = setTimeout(poll, 2000);
      }).catch(() => undefined);
    poll();
    return () => clearTimeout(timer);
  }, []);

  const read = (source: { url?: string; text?: string }) => run("read", async () => show(await wetlab.read(source)));
  const go = () => {
    const t = text.trim();
    if (!t) return;
    if (isUrl(t)) return read({ url: t });
    if (isProtocolText(t)) return read({ text: t });
    return run("find", async () => setFound(await wetlab.find(t)));
  };
  const searchHardware = (refresh: boolean) => {
    if (!bundle) return;
    const id = bundle.protocol.protocol_id;
    setQuote(null);
    setCats(Object.fromEntries(CATEGORY_IDS.map((c) => [c, { loading: true }])));
    for (const c of CATEGORY_IDS)
      wetlab.hardware(id, c, refresh).then((res) => setCats((old) => ({ ...old, [c]: res }))).catch((e: Error) => setCats((old) => ({ ...old, [c]: { error: e.message } })));
  };
  const ready = CATEGORY_IDS.map((c) => cats[c]).filter((c): c is Category => !!c && "products" in c);
  const loading = Object.values(cats).some((c) => "loading" in c);
  const mode = config?.creem_mode ?? "off";
  const button = "label flex h-10 items-center justify-between gap-6 rounded-[3px] bg-ink px-4 text-white transition-colors hover:bg-accent disabled:bg-neutral-300";

  return (
    <div className="min-h-full">
      <header className="sticky top-0 z-40 border-b border-line bg-paper/85 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-[1180px] items-center justify-between px-5 md:px-8">
          <a href="/" className="text-[17px] font-medium tracking-tight">
            KoneAI
          </a>
          <span className="label text-[10px] text-neutral-500">Protocol → plan → hardware → robot → pack</span>
        </div>
      </header>
      <main className="mx-auto flex max-w-[1180px] flex-col gap-6 px-5 py-8 md:px-8">
        <Card step="Step 1 · Keenable searches the web" title="Which protocol should the robot repeat?">
          <textarea
            rows={3}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Describe the protocol, name a paper or a kit, paste a link, or paste the protocol text itself"
            className="block w-full resize-y rounded-[3px] bg-paper px-4 py-3 text-[15px] leading-relaxed outline-none shadow-[inset_0_0_0_1px_var(--color-line)] placeholder:text-neutral-400 focus:shadow-[inset_0_0_0_1px_var(--color-ink)]"
          />
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <button onClick={go} disabled={!text.trim() || busy !== null} className={button}>
              {busy === "find" ? "Searching…" : busy === "read" ? "Reading…" : isUrl(text) ? "Read this page" : isProtocolText(text) ? "Read this text" : "Find it on the web"} <span aria-hidden="true">→</span>
            </button>
            <button onClick={() => run("read", async () => show(await wetlab.demo()))} disabled={busy !== null} className="label h-10 rounded-[3px] px-3 text-[10px] text-ink/70 shadow-[inset_0_0_0_1px_var(--color-line)] hover:text-ink">
              Open the saved qPCR example
            </button>
            {EXAMPLES.map((ex) => (
              <button key={ex} onClick={() => setText(ex)} className="label rounded-[3px] bg-paper px-2.5 py-1.5 text-[10px] text-ink/60 hover:text-ink">
                {ex.split(/ with | for | of /)[0]} ↗
              </button>
            ))}
          </div>
          {error && <p className="mt-3 rounded-[3px] bg-[#f7d4cf] px-3 py-2 text-[13px] text-[#7a1f14]">{error}</p>}
          {found && (
            <div className="mt-5">
              <p className="text-[12px] text-neutral-500">
                {found.search_provider} ran {found.queries.length} searches written by {found.written_by === "claude" ? "Claude" : "fixed rules"}: {found.queries.join(" · ")}
              </p>
              <ul className="mt-3 divide-y divide-line/70">
                {found.results.map((r) => (
                  <li key={r.url} className="flex items-start justify-between gap-4 py-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="label rounded-[3px] bg-ice px-1.5 py-0.5 text-[9px]">{r.kind}</span>
                        <a href={r.url} target="_blank" rel="noreferrer" className="truncate text-[14px] font-medium hover:text-accent">
                          {r.title}
                        </a>
                      </div>
                      <p className="mt-0.5 text-[11px] text-neutral-400">{r.site}</p>
                      <p className="mt-1 line-clamp-2 text-[13px] text-ink/70">{r.snippet}</p>
                    </div>
                    <button onClick={() => read({ url: r.url })} disabled={busy !== null} className="label h-8 shrink-0 rounded-[3px] bg-ink px-3 text-[10px] text-white hover:bg-accent disabled:bg-neutral-300">
                      Read this
                    </button>
                  </li>
                ))}
              </ul>
              {found.results.length === 0 && <p className="mt-3 text-[13px] text-neutral-500">No pages found. Try naming the kit or the paper.</p>}
            </div>
          )}
        </Card>

        {bundle && <ProtocolCard protocol={bundle.protocol} />}

        {bundle && (
          <Card
            step="Step 3 · Keenable finds, Claude reads, code checks"
            title="Hardware shortlist"
            aside={
              <div className="flex gap-2">
                <button onClick={() => searchHardware(ready.length > 0)} disabled={loading} className={button}>
                  {loading ? "Searching the web…" : ready.length ? "Search again now" : "Search hardware"} <span aria-hidden="true">→</span>
                </button>
              </div>
            }
          >
            <p className="max-w-[760px] text-[14px] text-ink/75">
              For each thing the plan needs, Keenable searches the web and reads the makers' pages. Claude records each figure with the sentence it came from, and a figure only counts (✓) if our code finds that sentence on the page. Hover a mark to see the quote; click it to open the page.
            </p>
            {bundle.saved_example && ready.length > 0 && <p className="mt-3 rounded-[3px] bg-ice px-3 py-2 text-[13px]">These figures are from the saved example run. "Search again now" repeats the search live.</p>}
            {CATEGORY_IDS.map((id) => {
              const c = cats[id];
              if (!c) return null;
              if ("loading" in c) return <p key={id} className="label mt-6 animate-pulse text-[10px] text-neutral-400">Searching: {id.replace(/_/g, " ")}…</p>;
              if ("error" in c) return <p key={id} className="mt-6 rounded-[3px] bg-[#f7d4cf] px-3 py-2 text-[13px] text-[#7a1f14]">{id.replace(/_/g, " ")}: {c.error}</p>;
              return <CategoryTable key={id} cat={c} />;
            })}
          </Card>
        )}

        {bundle && <SimCard protocol={bundle.protocol} cats={ready} />}

        {bundle && (ready.length > 0 || order) && (
          <Card step="Step 5 · Creem takes the payment" title="Protocol Pack">
            <div className="grid gap-6 md:grid-cols-[1fr_320px]">
              <div className="text-[14px] text-ink/80">
                <p>The pipetting plan (every transfer and well), the plate map, this hardware comparison and the page and quote behind every number, as one download.</p>
                <p className="mt-2">When you ask for the price we fingerprint exactly what you see here. The fingerprint goes into the Creem checkout, and the download is only built if the paid fingerprint still matches.</p>
                <p className="mt-2 text-[13px] text-neutral-500">Nothing in the pack has been run on a robot or checked at the bench.</p>
                <a href={`/studio/${bundle.protocol.protocol_id.replace(/[^A-Za-z0-9_-]/g, "").slice(0, 30)}?prompt=${encodeURIComponent("We move 96-well plates (12.8×8.5×1.4 cm) and tube racks (9×6×4 cm) from the bench into a carrier in a 30 m² lab")}`} className="label mt-4 inline-block text-[10px] text-accent underline">
                  Open the robot studio →
                </a>
              </div>
              <div className="rounded-[6px] bg-paper p-4 shadow-[inset_0_0_0_1px_var(--color-line)]">
                {order ? (
                  <div>
                    <div className={`label inline-block rounded-[3px] px-2 py-1 text-[10px] ${order.status === "paid" ? "bg-mint" : "bg-neutral-200"}`}>{order.status === "paid" ? "Paid" : "Waiting for payment"}</div>
                    <p className="mt-2 font-mono text-[11px] text-neutral-500">
                      {order.order_id} · proof: {order.payment.proof ?? "none yet"}
                    </p>
                    <p className="mt-1 break-all font-mono text-[11px] text-neutral-500">fingerprint {order.evidence_sha256.slice(0, 16)}…</p>
                    {order.download_url && (
                      <a href={API_URL + order.download_url} className={`${button} mt-4`}>
                        Download the Protocol Pack <span aria-hidden="true">↓</span>
                      </a>
                    )}
                  </div>
                ) : quote ? (
                  <div>
                    <div className="text-[28px] font-medium tracking-tight">{money(quote.price_cents, quote.currency)}</div>
                    <p className="mt-1 text-[12px] text-neutral-500">
                      {quote.evidence.products} products, {quote.evidence.verified} confirmed figures, {quote.evidence.protocol_numbers_verified} confirmed protocol numbers
                    </p>
                    <p className="mt-1 break-all font-mono text-[11px] text-neutral-500">fingerprint {quote.evidence_sha256.slice(0, 16)}…</p>
                    <button
                      onClick={() => run("pay", async () => { const c = await wetlab.checkout(quote.quote_id, accountId()); window.location.href = c.checkout_url; })}
                      disabled={busy !== null}
                      className={`${button} mt-4 w-full`}
                    >
                      {busy === "pay" ? "Opening checkout…" : mode === "off" ? "Pay (simulated)" : "Pay with Creem"} <span aria-hidden="true">→</span>
                    </button>
                    <p className="mt-2 text-[11px] text-neutral-500">
                      {mode === "off" && "No Creem key on the backend: this is a simulated payment."}
                      {mode === "test" && "Creem test mode: use card 4111 1111 1111 1111, any future date, any CVC. No money moves."}
                      {mode === "live" && "Creem is in LIVE mode: a real card will be charged."}
                    </p>
                  </div>
                ) : (
                  <button onClick={() => run("quote", async () => setQuote(await wetlab.quote(bundle.protocol.protocol_id)))} disabled={busy !== null || loading} className={`${button} w-full`}>
                    {busy === "quote" ? "Fingerprinting…" : "Get the price"} <span aria-hidden="true">→</span>
                  </button>
                )}
              </div>
            </div>
          </Card>
        )}
      </main>
    </div>
  );
}
