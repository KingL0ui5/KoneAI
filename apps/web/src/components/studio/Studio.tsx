import { useCallback, useEffect, useRef, useState } from "react";
import { accountId, api, API_URL, words, type Bom, type Brief, type ChatMessage, type Config, type Credits, type Job, type Quote, type Report, type RobotCard, type Scene, type ServoSpec, type Session } from "@/lib/api";
import type { SimManifest, SimStatus } from "@/lib/sim";
import ChatPanel from "./ChatPanel";
import LiveViewport, { type ViewportHandle } from "./LiveViewport";
import { BomCard, BriefCard, Button, Card, CheckoutCard, JobCard, ReportCard, RobotCardView, SpecCard } from "./Panels";

const DEMO_PROMPT = "I run a 2,000 m² warehouse. We pack phone cases (15×8×2 cm), cable reels (10 cm across) and small boxes (12×10×6 cm) into shipping cartons. Sometimes also large boxes (40×30×30 cm).";

type Live = SimStatus & { t: number };

/** The whole customer flow on one page: describe the job, watch the robot, see the proof, buy the Robot Pack. */
export default function Studio({ simId, initialPrompt }: { simId: string; initialPrompt?: string }) {
  const [prompt, setPrompt] = useState(initialPrompt ?? DEMO_PROMPT);
  const [config, setConfig] = useState<Config | null>(null);
  const [brief, setBrief] = useState<Brief | null>(null);
  const [scene, setScene] = useState<Scene | null>(null);
  const [robot, setRobot] = useState<RobotCard | null>(null);
  const [session, setSession] = useState<Session | null>(null);
  const [live, setLive] = useState<Live | null>(null);
  const [connected, setConnected] = useState(false);
  const [spawnable, setSpawnable] = useState<string[]>([]);
  const [carton, setCarton] = useState<string | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [spec, setSpec] = useState<ServoSpec | null>(null);
  const [bom, setBom] = useState<Bom | null>(null);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [credits, setCredits] = useState<Credits | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const [chatBusy, setChatBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const viewport = useRef<ViewportHandle>(null);
  const revision = useRef(0); // guards against results of an older scene arriving late
  const started = useRef(false);

  const guard = useCallback(async (work: () => Promise<void>) => {
    setError("");
    try {
      await work();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  /** Everything that follows from a built scene: live session, free validation, motor check, parts, quote. */
  const open = useCallback(
    async (next: Scene, card: RobotCard) => {
      const rev = ++revision.current;
      const fresh = () => revision.current === rev;
      setScene(next);
      setRobot(card);
      setReport(null);
      setBom(null);
      setQuote(null);
      setLive(null);
      setSession(await api.session(next.scene_id));
      setConnected(true);
      const refreshQuote = async () => {
        const [q, c] = await Promise.all([api.quote(next.scene_id), api.credits(accountId())]);
        if (fresh()) (setQuote(q), setCredits(c));
      };
      const pollValidation = async () => {
        const v = await api.validate(next.scene_id);
        if (!fresh()) return;
        if (v.status !== "done") return void setTimeout(() => guard(pollValidation), 1500);
        setReport(v.report);
        await refreshQuote();
      };
      guard(pollValidation);
      guard(async () => {
        const b = await api.bom(next.scene_id);
        if (fresh()) setBom(b);
      });
      guard(async () => setSpec(await api.servoSpec()));
    },
    [guard],
  );

  const readPrompt = useCallback(
    (text: string) =>
      guard(async () => {
        setBusy(true);
        try {
          setBrief(await api.brief(text));
        } finally {
          setBusy(false);
        }
      }),
    [guard],
  );

  /** Builds the warehouse for a brief. `robotId` switches the robot; without it the scene keeps the one it has. */
  const build = useCallback(
    (from: Brief, robotId?: string) =>
      guard(async () => {
        setBusy(true);
        try {
          const made = await api.buildScene(from, simId, robotId);
          setBrief(made.brief);
          await open(made.scene, made.robot_card);
        } finally {
          setBusy(false);
        }
      }),
    [guard, open, simId],
  );

  const pollJob = useCallback(
    (id: string) =>
      guard(async () => {
        const j = await api.job(id);
        setJob(j);
        if (!["done", "failed"].includes(j.status)) setTimeout(() => pollJob(id), 1500);
        else setCredits(await api.credits(accountId()));
      }),
    [guard],
  );

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const query = new URLSearchParams(location.search);
    history.replaceState(null, "", `/studio/${simId}`);
    guard(async () => setConfig(await api.config()));
    if (query.get("job")) pollJob(query.get("job")!);
    if (query.get("credits")) guard(async () => setNotice(`Payment confirmed by Creem. You now have ${(await api.credits(accountId())).credits} layout-change credits.`));
    if (initialPrompt) return void readPrompt(initialPrompt);
    // Returning to a saved studio (for example from the Creem checkout): restore it.
    api
      .scene(simId)
      .then((saved) => {
        if (saved.brief) setBrief(saved.brief);
        return guard(() => open(saved.scene, saved.robot_card));
      })
      .catch(() => undefined);
  }, [simId, initialPrompt, guard, open, pollJob, readPrompt]);

  const chat = (text: string) =>
    guard(async () => {
      if (!brief) return;
      const history: ChatMessage[] = [...messages, { role: "user", content: text }];
      setMessages(history);
      setChatBusy(true);
      try {
        const out = await api.briefChat(brief, history);
        setMessages([...history, { role: "assistant", content: out.reply, changed: out.changed }]);
        if (out.changed) {
          setBrief(out.brief);
          if (out.brief.items.some((i) => i.accepted)) await build(out.brief);
        }
      } catch (e) {
        setMessages([...history, { role: "assistant", content: `Something went wrong: ${e instanceof Error ? e.message : e}` }]);
      } finally {
        setChatBusy(false);
      }
    });

  const buy = () =>
    guard(async () => {
      if (!quote) return;
      const c = await api.checkout(quote.quote_id, accountId());
      if (c.mode !== "dev_simulated") return void (location.href = c.checkout_url);
      setNotice(c.note ?? "");
      await fetch(c.checkout_url, { mode: "no-cors" });
      pollJob(c.job_id!);
    });
  const buyCredits = () => guard(async () => void (location.href = (await api.creditsCheckout(accountId(), simId)).checkout_url));
  const useCredit = () =>
    guard(async () => {
      const r = await api.retrain(accountId(), simId);
      pollJob(r.job_id);
    });

  const onManifest = useCallback((m: SimManifest) => {
    setSpawnable(m.spawnable);
    setCarton(m.draggable.find((b) => b.startsWith("carton")) ?? null);
  }, []);
  const onDisconnect = useCallback(() => setConnected(false), []);

  return (
    <div className="flex h-screen flex-col">
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-black/10 px-4">
        <div className="flex items-center gap-3">
          <a href="/" className="flex items-center gap-2 text-sm font-semibold">
            <img src="/favicon.svg" alt="" className="h-5 w-5" /> <span className="font-mono tracking-[0.06em]">KONE<span className="text-accent">·</span>AI</span>
          </a>
          <span className="text-neutral-300">/</span>
          <span className="font-mono text-xs text-neutral-500">{simId}</span>
        </div>
        <div className="label flex items-center gap-4 text-[10px] text-neutral-500">
          {live && (
            <span>
              <span className={`mr-1.5 inline-block h-1.5 w-1.5 rounded-full ${connected ? "bg-emerald-500" : "bg-neutral-300"}`} />
              {connected ? "live simulation" : "disconnected"} · {live.t.toFixed(1)} s
            </span>
          )}
          {config && <span>{config.llm ? "Claude" : "rules"} · Keenable · Creem {config.creem_mode}</span>}
        </div>
      </header>

      <div className="grid min-h-0 flex-1 grid-cols-[400px_1fr_340px] grid-rows-[minmax(0,1fr)]">
        <aside className="space-y-3 overflow-y-auto border-r border-black/10 p-3">
          {!brief && (
            <Card tag="01 / Your job" title="Show us the job">
              <textarea
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                rows={5}
                className="mt-2 block w-full resize-none rounded-[4px] border border-line bg-paper p-2.5 text-sm outline-none focus:border-ink/40"
                placeholder="Describe your warehouse and what you pack, with sizes."
              />
              <div className="mt-3">
                <Button onClick={() => readPrompt(prompt)} disabled={busy || !prompt.trim()}>
                  {busy ? "Reading…" : "Read my description"}
                </Button>
              </div>
            </Card>
          )}
          {error && <p className="rounded-[4px] bg-accent/10 px-3 py-2 text-[13px] text-accent">{error}</p>}
          {notice && <p className="rounded-[4px] bg-emerald-500/10 px-3 py-2 text-[13px] text-emerald-700">{notice}</p>}
          {job && <JobCard job={job} downloadBase={API_URL} />}
          {brief && <BriefCard brief={brief} built={!!scene} busy={busy} onBuild={() => build(brief)} />}
          {robot && brief && <RobotCardView card={robot} busy={busy} onChoose={(id) => build(brief, id)} />}
          {scene && <ReportCard report={report} />}
          {spec && scene && robot?.params && <SpecCard spec={spec} />}
          {scene && <BomCard bom={bom} />}
          {quote && credits && config && <CheckoutCard quote={quote} credits={credits} config={config} bom={bom} busy={busy} onBuy={buy} onBuyCredits={buyCredits} onUseCredit={useCredit} />}
        </aside>

        <div className="relative min-w-0">
          <LiveViewport ref={viewport} session={session} scenery={scene?.scenery ?? null} onStatus={setLive} onManifest={onManifest} onDisconnect={onDisconnect} />
          {!scene && (
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
              <div className="rounded-xl border border-dashed border-black/15 px-6 py-4 text-center text-sm text-neutral-500">Your warehouse appears here once we have read your description</div>
            </div>
          )}
          {live && (
            <div className="pointer-events-none absolute left-3 top-3 rounded-xl border border-black/10 bg-white/90 px-3.5 py-2.5 backdrop-blur">
              <div className="text-[19px] tracking-tight">
                {live.items_packed} / {live.items_total} packed
              </div>
              <div className="label mt-0.5 text-[10px] text-neutral-500">
                robot: {words(live.phase)}
                {live.target ? ` · ${words(live.target)}` : ""}
              </div>
            </div>
          )}
          {live && (
            <div className="absolute bottom-3 left-3 right-3 flex flex-wrap items-center gap-1.5">
              {spawnable.map((id) => (
                <Button key={id} quiet onClick={() => viewport.current?.send([{ type: "spawn", item_id: id }])}>
                  Drop a {words(id)}
                </Button>
              ))}
              {carton && (
                <Button quiet onClick={() => viewport.current?.send([{ type: "push", body: carton, force: [8 * (Math.random() - 0.3), -6 * Math.random(), 0], duration_s: 0.25 }])}>
                  Push the carton
                </Button>
              )}
              <Button quiet onClick={() => viewport.current?.send([{ type: "reset" }])}>
                Start again
              </Button>
              <span className="ml-auto text-[11px] text-neutral-500">drag an item or the carton · drag empty space to orbit · scroll to zoom</span>
            </div>
          )}
        </div>

        <ChatPanel messages={messages} busy={chatBusy} enabled={!!brief} model={config?.llm ?? null} onSend={chat} />
      </div>
    </div>
  );
}
