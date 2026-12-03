import { useEffect, useRef, useState } from "react";
import { accountId, api, API_URL, type Config } from "@/lib/api";
import { isPaper, paperText } from "@/lib/paper";
import { CATEGORY_IDS, isProtocolText, isUrl, wetlab, type Bundle, type Category, type Found, type PackOrder, type PackQuote } from "@/lib/wetlab";
import HardwareStage, { type CatState } from "./HardwareStage";
import PackStage from "./PackStage";
import ProtocolStage from "./ProtocolStage";
import RunStage from "./RunStage";

type StageId = "ask" | "protocol" | "run" | "hardware" | "pack";
const STAGES: { id: StageId; label: string }[] = [
  { id: "ask", label: "Source" },
  { id: "protocol", label: "Protocol" },
  { id: "run", label: "Robot run" },
  { id: "hardware", label: "Hardware" },
  { id: "pack", label: "Pack" },
];
const EXAMPLES = [
  "a SYBR Green qPCR with a 7-point standard curve",
  "How do I set up a TaqMan probe qPCR for gene expression?",
  "a one-step RT-qPCR from RNA, 20 µL reactions",
];
const WORKING = {
  find: "Claude is writing the searches and Keenable is running them",
  paper: "Reading your paper in the browser",
  read: "Claude is recording every number with its quote, then code checks each quote against the source",
};

function useTypewriter(words: string[], active: boolean) {
  const [text, setText] = useState("");
  useEffect(() => {
    if (!active) return;
    let word = 0;
    let i = 0;
    let deleting = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = () => {
      const w = words[word];
      i += deleting ? -1 : 1;
      setText(w.slice(0, i));
      let delay = deleting ? 22 : 50;
      if (!deleting && i === w.length) [deleting, delay] = [true, 1800];
      else if (deleting && i === 0) [deleting, word, delay] = [false, (word + 1) % words.length, 300];
      timer = setTimeout(tick, delay);
    };
    timer = setTimeout(tick, 400);
    return () => clearTimeout(timer);
  }, [words, active]);
  return text;
}

export default function ProtocolFlow() {
  const [text, setText] = useState("");
  const [focused, setFocused] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState<"find" | "paper" | "read" | "pay" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [found, setFound] = useState<Found | null>(null);
  const [bundle, setBundle] = useState<Bundle | null>(null);
  const [cats, setCats] = useState<Record<string, CatState>>({});
  const [quote, setQuote] = useState<PackQuote | null>(null);
  const [order, setOrder] = useState<PackOrder | null>(null);
  const [config, setConfig] = useState<Config | null>(null);
  const [stage, setStage] = useState<StageId>("ask");
  const file = useRef<HTMLInputElement>(null);
  const typed = useTypewriter(EXAMPLES, !text && !focused && !bundle);

  const load = (b: Bundle) => {
    setBundle(b);
    setCats(Object.fromEntries(b.shortlist.categories.map((c) => [c.id, c])));
    setQuote(null);
  };
  const show = (b: Bundle) => {
    load(b);
    setStage("protocol");
    window.history.replaceState(null, "", `/protocol?id=${b.protocol.protocol_id}`);
  };
  const run = async (what: NonNullable<typeof busy>, job: () => Promise<unknown>) => {
    setBusy(what);
    setError(null);
    try {
      await job();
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
    const orderId = q.get("order");
    if (id)
      (id === "p_demo_qpcr" ? wetlab.demo() : wetlab.get(id))
        .then((b) => {
          load(b);
          setStage(orderId ? "pack" : "protocol");
        })
        .catch(() => undefined);
    if (!orderId) return;
    let tries = 0;
    let timer: ReturnType<typeof setTimeout>;
    const poll = () =>
      wetlab
        .order(orderId)
        .then((o) => {
          setOrder(o);
          if (o.status === "awaiting_payment" && tries++ < 30) timer = setTimeout(poll, 2000);
        })
        .catch(() => undefined);
    poll();
    return () => clearTimeout(timer);
  }, []);

  const read = (source: { url?: string; text?: string; title?: string }) => run("read", async () => show(await wetlab.read(source)));
  const go = (request = text) => {
    const t = request.trim();
    if (!t || busy) return;
    if (isUrl(t)) return read({ url: t });
    if (isProtocolText(t)) return read({ text: t });
    return run("find", async () => setFound(await wetlab.find(t)));
  };
  const paper = (f: File | undefined) => {
    if (!f || busy) return;
    if (!isPaper(f)) return setError("Drop a PDF or a text file.");
    return run("paper", async () => {
      const p = await paperText(f);
      setBusy("read");
      show(await wetlab.read({ text: p.text, title: p.title }));
    });
  };
  const searchHardware = (refresh: boolean) => {
    if (!bundle) return;
    const id = bundle.protocol.protocol_id;
    setQuote(null);
    setCats(Object.fromEntries(CATEGORY_IDS.map((c) => [c, { loading: true }])));
    for (const c of CATEGORY_IDS)
      wetlab
        .hardware(id, c, refresh)
        .then((res) => setCats((old) => ({ ...old, [c]: res })))
        .catch((e: Error) => setCats((old) => ({ ...old, [c]: { error: e.message } })));
  };
  const buy = () =>
    bundle &&
    run("pay", async () => {
      const q = await wetlab.quote(bundle.protocol.protocol_id);
      setQuote(q);
      window.location.href = (await wetlab.checkout(q.quote_id, accountId())).checkout_url;
    });
  const startOver = () => {
    setBundle(null);
    setFound(null);
    setOrder(null);
    setText("");
    setStage("ask");
    window.history.replaceState(null, "", "/protocol");
  };
  const ready = CATEGORY_IDS.map((c) => cats[c]).filter((c): c is Category => !!c && "products" in c);

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-40 flex h-12 shrink-0 items-center justify-between border-b border-black/10 bg-paper/90 px-4 backdrop-blur">
        <div className="flex items-center gap-3">
          <a href="/" className="flex items-center gap-2 text-sm font-semibold">
            <img src="/favicon.svg" alt="" className="h-5 w-5" />{" "}
            <span className="font-mono tracking-[0.06em]">
              KONE<span className="text-accent">·</span>AI
            </span>
          </a>
          <span className="text-neutral-300">/</span>
          <span className="font-mono text-xs text-neutral-500">{bundle ? bundle.protocol.protocol_id : "protocol"}</span>
          {bundle && (
            <nav className="label hidden items-center gap-2 text-[10px] sm:flex">
              {STAGES.map((s, i) => (
                <span key={s.id} className="flex items-center gap-2">
                  {i > 0 && <span className="text-neutral-300">→</span>}
                  <button onClick={() => (s.id === "ask" ? startOver() : setStage(s.id))} className={`uppercase tracking-[0.12em] ${stage === s.id ? "text-ink" : "text-ink/40 hover:text-accent"}`}>
                    {s.label}
                  </button>
                </span>
              ))}
            </nav>
          )}
        </div>
        <div className="label text-[10px] text-neutral-500">{config && `${config.llm ? "Claude" : "rules"} · Keenable · Creem ${config.creem_mode}`}</div>
      </header>

      {error && stage !== "ask" && <p className="mx-4 mt-3 rounded-[3px] bg-[#f7d4cf] px-3 py-2 text-[13px] text-[#7a1f14]">{error}</p>}

      {stage === "ask" && (
        <main className="lab-glow lab-dots relative isolate flex flex-1 flex-col items-center overflow-hidden px-5 pb-24 pt-[12vh]">
          <p className="label text-ink/55">[ Paper → Protocol → Robot run ]</p>
          <h1 className="mt-6 text-center text-[42px] font-normal leading-[0.98] tracking-[-0.045em] sm:text-[68px]">
            What should the
            <br />
            robot run?
          </h1>
          <p className="mt-6 max-w-xl text-center text-lg text-ink/60">Drop a paper, search for one, or type the protocol yourself. Kone writes the protocol out step by step, checks every number against the source, and the robot runs it on a virtual bench.</p>

          <div className="mt-10 w-full max-w-[700px]">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                go();
              }}
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragging(false);
                paper(e.dataTransfer.files[0]);
              }}
              className={`relative rounded-[6px] bg-white transition-shadow ${dragging ? "shadow-[0_0_0_2px_var(--color-accent),0_24px_48px_-24px_rgb(12_156_140/0.4)]" : "shadow-[0_0_0_1px_rgb(7_9_16/0.06),0_24px_48px_-24px_rgb(12_156_140/0.28)] focus-within:shadow-[0_0_0_1px_rgb(7_9_16/0.25),0_24px_48px_-24px_rgb(12_156_140/0.4)]"}`}
            >
              <div className="label flex items-center justify-between border-b border-line px-4 py-2.5 text-[10px] text-neutral-400">
                <span className="flex items-center gap-2">
                  <span className="h-1.5 w-1.5 rounded-full bg-accent" /> Your protocol or question
                </span>
                <span>Keenable · Claude</span>
              </div>
              <textarea
                rows={2}
                value={text}
                onChange={(e) => setText(e.target.value)}
                onFocus={() => setFocused(true)}
                onBlur={() => setFocused(false)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    go();
                  }
                }}
                placeholder={focused ? "A protocol, a question, a link, or the protocol text itself" : typed}
                className="block max-h-[220px] w-full resize-none bg-transparent px-4 pt-3 text-[17px] leading-relaxed text-ink outline-none placeholder:text-neutral-400"
              />
              <div className="flex items-center justify-between px-4 pb-3 pt-1">
                <span className="label flex items-center gap-3 text-[10px] text-neutral-400">
                  ↵ to find
                  <button type="button" onClick={() => file.current?.click()} className="uppercase tracking-[0.12em] text-ink/60 underline decoration-line underline-offset-4 hover:text-accent">
                    or drop a paper (PDF)
                  </button>
                  <input ref={file} type="file" accept=".pdf,.txt,.md,application/pdf,text/plain" className="hidden" onChange={(e) => paper(e.target.files?.[0])} />
                </span>
                <button type="submit" disabled={!text.trim() || busy !== null} className="label flex h-9 w-[150px] items-center justify-between rounded-[3px] bg-ink px-4 text-white transition-colors hover:bg-accent disabled:bg-neutral-300">
                  {busy ? "Working…" : "Find it"} <span aria-hidden="true">→</span>
                </button>
              </div>
              {dragging && <div className="pointer-events-none absolute inset-0 flex items-center justify-center rounded-[6px] bg-mint/85 text-[17px] text-ink">Drop the paper to read it</div>}
            </form>

            {busy && busy !== "pay" ? (
              <p className="mt-5 flex items-center justify-center gap-3 text-center text-[14px] text-ink/70">
                <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-accent" /> {WORKING[busy]}…
              </p>
            ) : (
              <div className="mt-4 flex flex-wrap justify-center gap-1.5">
                {["SYBR Green qPCR", "TaqMan probe qPCR", "RT-qPCR"].map((ex) => (
                  <button key={ex} onClick={() => { setText(`${ex} protocol with a standard curve`); go(`${ex} protocol with a standard curve`); }} className="label rounded-[3px] bg-white/55 px-2.5 py-1.5 text-[10px] text-ink/70 backdrop-blur transition hover:bg-white hover:text-ink">
                    {ex} ↗
                  </button>
                ))}
                <button onClick={() => run("read", async () => show(await wetlab.demo()))} className="label rounded-[3px] bg-ink/85 px-2.5 py-1.5 text-[10px] text-white backdrop-blur transition hover:bg-accent">
                  See a finished example →
                </button>
              </div>
            )}
            {error && <p className="mt-4 rounded-[3px] bg-[#f7d4cf] px-3 py-2 text-[13px] text-[#7a1f14]">{error}</p>}

            {found && !busy && (
              <section className="mt-8 overflow-hidden rounded-[6px] bg-white shadow-[0_0_0_1px_rgb(12_33_38/0.06)]">
                <div className="label flex items-center justify-between border-b border-line px-4 py-2.5 text-[10px] text-neutral-400">
                  <span>
                    {found.search_provider} found {found.results.length} pages
                  </span>
                  <span>pick one to read</span>
                </div>
                {found.results.length === 0 && <p className="px-4 py-4 text-[14px] text-ink/60">Nothing found. Try other words, or paste a link.</p>}
                {found.results.slice(0, 5).map((r) => (
                  <button key={r.url} onClick={() => read({ url: r.url })} className="group flex w-full items-center gap-4 border-b border-line px-4 py-3 text-left last:border-b-0 hover:bg-paper">
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[15px] text-ink">{r.title}</span>
                      <span className="mt-0.5 block truncate text-[12px] text-neutral-500">
                        {r.site} · {r.snippet}
                      </span>
                    </span>
                    <span className="label shrink-0 text-[10px] text-ink/50 group-hover:text-accent">Read →</span>
                  </button>
                ))}
                <p className="px-4 py-2.5 text-[11px] text-neutral-400">
                  Searches written by {found.written_by.startsWith("claude") ? "Claude" : "rules"}: {found.queries.join(" · ")}
                </p>
              </section>
            )}
          </div>
        </main>
      )}

      {bundle && stage === "protocol" && <ProtocolStage protocol={bundle.protocol} onRun={() => setStage("run")} onBack={startOver} />}
      {bundle && stage === "run" && <RunStage protocol={bundle.protocol} cats={ready} onNext={() => setStage("hardware")} />}
      {bundle && stage === "hardware" && <HardwareStage protocol={bundle.protocol} cats={cats} onSearch={searchHardware} onNext={() => setStage("pack")} />}
      {bundle && stage === "pack" && (
        <PackStage bundle={bundle} ready={ready} quote={quote} order={order} config={config} busy={busy === "pay"} onBuy={buy} onHardware={() => setStage("hardware")} onBack={() => setStage("run")} />
      )}
    </div>
  );
}
