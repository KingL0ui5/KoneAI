import { useEffect, useRef, useState } from "react";
import { api, API_URL, type Config } from "@/lib/api";
import { isPaper, paperText } from "@/lib/paper";
import { isProtocolText, isUrl, loadBundle, num, studioPath, studioUrl, wetlab, type Bundle, type Found } from "@/lib/wetlab";
import ProtocolStage from "./ProtocolStage";
import RunStage from "./RunStage";

type StageId = "ask" | "protocol" | "run";
/** The whole journey. The first three steps are on this page; the rest are in the 3D studio. */
const STAGES: { id: StageId; label: string }[] = [
  { id: "ask", label: "Source" },
  { id: "protocol", label: "Protocol" },
  { id: "run", label: "Robot run" },
];
const AFTER = ["3D simulation", "Training", "Results + Pack"];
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
const TOP = 5;
const day = (iso?: string | null) => (iso && !Number.isNaN(Date.parse(iso)) ? new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : null);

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
  const [busy, setBusy] = useState<"find" | "paper" | "read" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [found, setFound] = useState<Found | null>(null);
  const [bundle, setBundle] = useState<Bundle | null>(null);
  const [standard, setStandard] = useState<Bundle | null>(null); // the saved standard protocol: no AI call to load it
  const [config, setConfig] = useState<Config | null>(null);
  const [stage, setStage] = useState<StageId>("ask");
  const file = useRef<HTMLInputElement>(null);
  const typed = useTypewriter(EXAMPLES, !text && !focused && !bundle);

  const show = (b: Bundle) => {
    setBundle(b);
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
    const id = q.get("id");
    // An order belongs to the results page in the studio, where the Protocol Pack is sold.
    if (id && q.get("order")) return window.location.replace(`${studioPath(id, "/pack")}?order=${encodeURIComponent(q.get("order")!)}`);
    api.config().then(setConfig).catch(() => setError(`The backend at ${API_URL} is not answering.`));
    wetlab.demo().then(setStandard).catch(() => undefined);
    if (id)
      loadBundle(id)
        .then((b) => {
          setBundle(b);
          setStage("protocol");
        })
        .catch(() => undefined);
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
  const useStandard = () => run("read", async () => show(standard ?? (await wetlab.demo())));
  const startOver = () => {
    setBundle(null);
    setFound(null);
    setText("");
    setStage("ask");
    window.history.replaceState(null, "", "/protocol");
  };
  // Demo: open the prepared wet-lab bench (labware scene with a trained protocol policy) instead of building a new one.
  const DEMO_SCENE = "56d52b5d";
  const toStudio = () => bundle && (window.location.href = DEMO_SCENE ? `/studio/${DEMO_SCENE}` : studioUrl(bundle.protocol.protocol_id));
  const sp = standard?.protocol;
  const top = found?.results.slice(0, TOP) ?? [];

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
          <span className="max-w-[320px] truncate text-xs text-neutral-500" title={bundle?.protocol.title}>{bundle ? bundle.protocol.title : "Protocol"}</span>
          <nav className="label hidden items-center gap-2 whitespace-nowrap text-[10px] lg:flex">
            {STAGES.map((s, i) => (
              <span key={s.id} className="flex items-center gap-2">
                {i > 0 && <span className="text-neutral-300">→</span>}
                <button disabled={!bundle && s.id !== "ask"} onClick={() => (s.id === "ask" ? startOver() : setStage(s.id))} className={`uppercase tracking-[0.12em] ${stage === s.id ? "text-ink underline decoration-accent decoration-2 underline-offset-[6px]" : bundle ? "text-ink/45 hover:text-accent" : "text-ink/30"}`}>
                  <span className="mr-1.5 font-mono text-accent">{i + 1}</span>
                  {s.label}
                </button>
              </span>
            ))}
            {AFTER.map((label, i) => (
              <span key={label} className="flex items-center gap-2 text-ink/30">
                <span className="text-neutral-300">→</span>
                <span className="uppercase tracking-[0.12em]">
                  <span className="mr-1.5 font-mono">{i + 4}</span>
                  {label}
                </span>
              </span>
            ))}
          </nav>
        </div>
        <div className="label text-[10px] text-neutral-500">{config && `${config.llm ? "Claude" : "rules"} · Keenable · Creem ${config.creem_mode}`}</div>
      </header>

      {error && stage !== "ask" && <p className="mx-4 mt-3 rounded-[3px] bg-[#f7d4cf] px-3 py-2 text-[13px] text-[#7a1f14]">{error}</p>}

      {stage === "ask" && (
        <main className="lab-glow lab-dots relative isolate flex flex-1 flex-col items-center overflow-hidden px-5 pb-24 pt-[6vh]">
          <p className="label text-ink/55">[ Protocol → Robot run → 3D simulation → Training → Pack ]</p>
          <h1 className="mt-6 text-center text-[42px] font-normal leading-[0.98] tracking-[-0.045em] sm:text-[68px]">
            What should the
            <br />
            robot run?
          </h1>
          <p className="mt-5 max-w-xl text-center text-lg text-ink/60">Use the standard qPCR protocol, search for a paper, or drop your own. Every number is checked against its source before the robot runs it.</p>

          <div className="mt-8 w-full max-w-[700px]">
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
                  <span className="h-1.5 w-1.5 rounded-full bg-accent" /> Search for a paper, or paste a protocol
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
                  ↵ to search
                  <button type="button" onClick={() => file.current?.click()} className="uppercase tracking-[0.12em] text-ink/60 underline decoration-line underline-offset-4 hover:text-accent">
                    or drop a paper (PDF)
                  </button>
                  <input ref={file} type="file" accept=".pdf,.txt,.md,application/pdf,text/plain" className="hidden" onChange={(e) => paper(e.target.files?.[0])} />
                </span>
                <button type="submit" disabled={!text.trim() || busy !== null} className="label flex h-9 w-[170px] items-center justify-between rounded-[3px] bg-ink px-4 text-white transition-colors hover:bg-accent disabled:bg-neutral-300">
                  {busy ? "Working…" : "Search papers"} <span aria-hidden="true">→</span>
                </button>
              </div>
              {dragging && <div className="pointer-events-none absolute inset-0 flex items-center justify-center rounded-[6px] bg-mint/85 text-[17px] text-ink">Drop the paper to read it</div>}
            </form>

            <section className="mt-3 overflow-hidden rounded-[6px] bg-white shadow-[0_0_0_2px_var(--color-accent)]">
              <div className="flex flex-wrap items-center justify-between gap-2 bg-mint/60 px-4 py-2">
                <span className="label flex items-center gap-2 text-[10px] text-ink">
                  <span className="h-1.5 w-1.5 rounded-full bg-accent" /> Standard option
                </span>
                <span className="label text-[10px] text-ink/55">No search needed · already checked</span>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-3 px-4 py-3">
                <div className="min-w-0 flex-1">
                  <h2 className="text-[18px] leading-snug tracking-tight text-ink">{sp?.title ?? "Standard SYBR Green qPCR with a standard curve"}</h2>
                  <p className="mt-1 text-[12px] leading-relaxed text-neutral-500">
                    {sp
                      ? `${num(sp.plan.reaction.total_volume_ul)} µL per reaction · ${sp.plan.dilution_series.points}-point standard curve, ${num(sp.plan.dilution_series.dilution_factor)}-fold · ${sp.plan.totals.wells} wells · ${sp.evidence.verified} of ${sp.evidence.numbers_quoted} numbers confirmed`
                      : "20 µL reactions · 7-point standard curve · one 96-well plate"}
                    {sp?.source.url && (
                      <>
                        {" · "}
                        <a href={sp.source.url} target="_blank" rel="noopener" className="text-accent hover:underline">
                          {new URL(sp.source.url).hostname.replace(/^www[.]/, "")} ↗
                        </a>
                      </>
                    )}
                  </p>
                </div>
                <button onClick={useStandard} disabled={busy !== null} className="label flex h-10 shrink-0 items-center gap-4 rounded-[3px] bg-accent px-4 text-[11px] text-white transition-colors hover:bg-ink disabled:bg-neutral-300">
                  Use the standard protocol <span aria-hidden="true">→</span>
                </button>
              </div>
            </section>

            {busy ? (
              <p className="mt-5 flex items-center justify-center gap-3 text-center text-[14px] text-ink/70">
                <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-accent" /> {WORKING[busy]}…
              </p>
            ) : (
              <div className="mt-4 flex flex-wrap items-center justify-center gap-1.5">
                <span className="label mr-1 text-[10px] text-ink/45">Or search for</span>
                {["SYBR Green qPCR", "TaqMan probe qPCR", "RT-qPCR"].map((ex) => (
                  <button key={ex} onClick={() => { setText(`${ex} protocol with a standard curve`); go(`${ex} protocol with a standard curve`); }} className="label rounded-[3px] bg-white/55 px-2.5 py-1.5 text-[10px] text-ink/70 backdrop-blur transition hover:bg-white hover:text-ink">
                    {ex} ↗
                  </button>
                ))}
              </div>
            )}
            {error && <p className="mt-4 rounded-[3px] bg-[#f7d4cf] px-3 py-2 text-[13px] text-[#7a1f14]">{error}</p>}
          </div>

          {found && !busy && (
            <section className="mt-10 w-full max-w-[860px]">
              <div className="flex flex-wrap items-end justify-between gap-2">
                <h2 className="text-[22px] tracking-tight text-ink">
                  Top {top.length} of the {found.results.length} pages {found.search_provider} found
                </h2>
                <span className="label text-[10px] text-ink/55">Choose one · Claude turns it into the protocol</span>
              </div>
              {found.results.length === 0 && <p className="mt-3 rounded-[6px] bg-white px-4 py-4 text-[14px] text-ink/60">Nothing found. Try other words, or paste a link.</p>}
              <ol className="mt-3 space-y-2.5">
                {top.map((r, i) => (
                  <li key={r.url} className="flex flex-col gap-4 rounded-[6px] bg-white p-4 shadow-[0_0_0_1px_rgb(12_33_38/0.06)] sm:flex-row sm:items-center">
                    <span className="flex h-9 w-9 shrink-0 items-center justify-center self-start rounded-full bg-mint font-mono text-[15px] text-ink">{i + 1}</span>
                    <div className="min-w-0 flex-1">
                      <h3 className="text-[16px] leading-snug text-ink">{r.title}</h3>
                      <dl className="mt-2 grid grid-cols-[76px_1fr] gap-x-3 gap-y-1 text-[12px] leading-snug">
                        <dt className="label pt-0.5 text-[9px] text-neutral-400">Source</dt>
                        <dd>
                          <a href={r.url} target="_blank" rel="noopener" className="text-accent hover:underline">
                            {r.site} ↗
                          </a>
                          <span className="ml-2 rounded-[3px] bg-paper px-1.5 py-0.5 text-[11px] text-ink/70">{r.kind}</span>
                        </dd>
                        {day(r.published_at) && (
                          <>
                            <dt className="label pt-0.5 text-[9px] text-neutral-400">Published</dt>
                            <dd className="text-ink/70">{day(r.published_at)}</dd>
                          </>
                        )}
                        <dt className="label pt-0.5 text-[9px] text-neutral-400">It says</dt>
                        <dd className="line-clamp-3 text-ink/70">{r.snippet || "No preview text for this page."}</dd>
                        <dt className="label pt-0.5 text-[9px] text-neutral-400">Found by</dt>
                        <dd className="text-neutral-500">the search “{r.found_by}”</dd>
                      </dl>
                    </div>
                    <button onClick={() => read({ url: r.url })} className="label flex h-9 shrink-0 items-center gap-3 self-start rounded-[3px] bg-ink px-3.5 text-[10px] text-white transition-colors hover:bg-accent sm:self-center">
                      Use this one <span aria-hidden="true">→</span>
                    </button>
                  </li>
                ))}
              </ol>
              <p className="mt-3 text-[11px] text-neutral-500">
                Searches written by {found.written_by.startsWith("claude") ? "Claude" : "rules"} and run by {found.search_provider}: {found.queries.join(" · ")}
              </p>
            </section>
          )}

        </main>
      )}

      {bundle && stage === "protocol" && <ProtocolStage protocol={bundle.protocol} onRun={() => setStage("run")} onBack={startOver} />}
      {bundle && stage === "run" && <RunStage protocol={bundle.protocol} onNext={toStudio} />}
    </div>
  );
}
