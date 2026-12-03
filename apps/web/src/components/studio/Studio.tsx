import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { accountId, api, API_URL, words, type Bom, type Brief, type ChatMessage, type Config, type Credits, type Job, type Quote, type Report, type RobotCard, type Scene, type SceneBundle, type ServoSpec, type Session } from "@/lib/api";
import type { SimManifest, SimStatus } from "@/lib/sim";
import { STAGES, type Stage } from "@/lib/stages";
import ChatPanel from "./ChatPanel";
import LiveViewport, { type ViewportHandle } from "./LiveViewport";
import { BomCard, BriefCard, Button, Card, CheckoutCard, JobCard, ReportCard, RobotCardView, SpecCard } from "./Panels";

const DEMO_PROMPT = "I run a 2,000 m² warehouse. We pack phone cases (15×8×2 cm), cable reels (10 cm across) and small boxes (12×10×6 cm) into shipping cartons. Sometimes also large boxes (40×30×30 cm).";

type Live = SimStatus & { t: number };
const Note = ({ children }: { children: ReactNode }) => <p className="mt-2 text-[12px] leading-relaxed text-neutral-500">{children}</p>;

/**
 * The customer flow in four stages. Environment: describe the job and arrange the packing station while the robot
 * is parked. Practice: placeholder, training is not built. Live: watch the robot work on that layout, give feedback.
 * Robot Pack: parts, test report and checkout.
 */
export default function Studio({ simId, initialStage = "environment", initialPrompt }: { simId: string; initialStage?: Stage; initialPrompt?: string }) {
  const [stage, setStage] = useState<Stage>(initialStage);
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
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);
  const [chatBusy, setChatBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const viewport = useRef<ViewportHandle>(null);
  const moved = useRef(false); // something was dragged in the Environment stage and is not saved yet
  const started = useRef(false);

  const guard = useCallback(async (work: () => Promise<void>) => {
    setError("");
    try {
      await work();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  /** A new scene revision: what was tested, priced and sourced for the previous one no longer applies. */
  const open = useCallback((made: SceneBundle) => {
    moved.current = false;
    setScene(made.scene);
    setRobot(made.robot_card);
    if (made.brief) setBrief(made.brief);
    setReport(null);
    setBom(null);
    setQuote(null);
  }, []);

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
          open(await api.buildScene(from, simId, robotId));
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

  /** Change stage. Leaving Environment keeps the layout: where the items and the carton were dragged to is saved. */
  const go = (next: Stage, push = true) =>
    guard(async () => {
      const poses = stage === "environment" && scene && moved.current ? viewport.current?.layout() : undefined;
      if (poses && Object.keys(poses).length) open(await api.saveLayout(scene!.scene_id, poses));
      setStage(next);
      if (push) history.pushState(null, "", `/studio/${simId}${STAGES.find((s) => s.id === next)!.path}`);
    });
  const goRef = useRef(go);
  goRef.current = go;

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const query = new URLSearchParams(location.search);
    history.replaceState(null, "", location.pathname);
    window.addEventListener("popstate", () => goRef.current(STAGES.find((s) => `/studio/${simId}${s.path}` === location.pathname)?.id ?? "environment", false));
    guard(async () => setConfig(await api.config()));
    if (query.get("job")) pollJob(query.get("job")!);
    if (query.get("credits")) guard(async () => setNotice(`Payment confirmed by Creem. You now have ${(await api.credits(accountId())).credits} layout-change credits.`));
    if (initialPrompt) return void readPrompt(initialPrompt);
    // Returning to a saved studio (a reload, a later stage's link, or the Creem checkout): restore it.
    api
      .scene(simId)
      .then(open)
      .catch(() => void (initialStage !== "environment" && goRef.current("environment"))); // nothing built yet: the later stages have nothing to show
  }, [simId, initialStage, initialPrompt, guard, open, pollJob, readPrompt]);

  // The 3D window. Environment: an "edit" session, the arm is parked. Live: the controller runs. Otherwise none.
  const mode = stage === "environment" ? "edit" : stage === "live" ? "live" : null;
  const sceneKey = scene && `${scene.scene_id}:${scene.revision}`;
  useEffect(() => {
    setSession(null);
    setLive(null);
    if (!scene || !mode) return;
    let stale = false;
    guard(async () => {
      const s = await api.session(scene.scene_id, mode);
      if (stale) return;
      setSession(s);
      setConnected(true);
    });
    return () => {
      stale = true;
    };
  }, [sceneKey, mode, guard]);

  // The free test suite runs once the layout is settled (any stage after Environment); the quote follows the report.
  const testing = stage !== "environment";
  useEffect(() => {
    if (!scene || !testing) return;
    let stale = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = () =>
      guard(async () => {
        const v = await api.validate(scene.scene_id);
        if (stale) return;
        if (v.status !== "done") return void (timer = setTimeout(poll, 1500));
        setReport(v.report);
        const [q, c] = await Promise.all([api.quote(scene.scene_id), api.credits(accountId())]);
        if (!stale) (setQuote(q), setCredits(c));
      });
    poll();
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [sceneKey, testing, guard]);

  // Parts and the motor check are only shown with the Robot Pack.
  useEffect(() => {
    if (!scene || stage !== "pack") return;
    let stale = false;
    guard(async () => {
      const b = await api.bom(scene.scene_id);
      if (!stale) setBom(b);
    });
    guard(async () => setSpec(await api.servoSpec()));
    return () => {
      stale = true;
    };
  }, [sceneKey, stage, guard]);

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
  const sendFeedback = () =>
    guard(async () => {
      await api.feedback(simId, feedback);
      setFeedback("");
      setNotice("Feedback saved with this layout.");
    });

  const onManifest = useCallback((m: SimManifest) => {
    setSpawnable(m.spawnable);
    setCarton(m.draggable.find((b) => b.startsWith("carton")) ?? null);
  }, []);
  const onDisconnect = useCallback(() => setConnected(false), []);
  const onDrag = useCallback(() => void (moved.current = true), []);
  const reset = () => {
    viewport.current?.send([{ type: "reset" }]);
    moved.current = false;
  };

  const alerts = (
    <>
      {error && <p className="rounded-[4px] bg-accent/10 px-3 py-2 text-[13px] text-accent">{error}</p>}
      {notice && <p className="rounded-[4px] bg-emerald-500/10 px-3 py-2 text-[13px] text-emerald-700">{notice}</p>}
    </>
  );
  const window3d = (
    <div className="relative min-w-0">
      <LiveViewport ref={viewport} session={session} scenery={scene?.scenery ?? null} onStatus={setLive} onManifest={onManifest} onDisconnect={onDisconnect} onDrag={onDrag} />
      {!scene && (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
          <div className="rounded-xl border border-dashed border-black/15 px-6 py-4 text-center text-sm text-neutral-500">Your warehouse appears here once we have read your description</div>
        </div>
      )}
      {live && (
        <div className="pointer-events-none absolute left-3 top-3 rounded-xl border border-black/10 bg-white/90 px-3.5 py-2.5 backdrop-blur">
          {mode === "edit" ? (
            <>
              <div className="text-[19px] tracking-tight">Arrange your station</div>
              <div className="label mt-0.5 text-[10px] text-neutral-500">robot: parked and switched off</div>
            </>
          ) : (
            <>
              <div className="text-[19px] tracking-tight">
                {live.items_packed} / {live.items_total} packed
              </div>
              <div className="label mt-0.5 text-[10px] text-neutral-500">
                robot: {words(live.phase)}
                {live.target ? ` · ${words(live.target)}` : ""}
              </div>
            </>
          )}
        </div>
      )}
      {live && (
        <div className="absolute bottom-3 left-3 right-3 flex flex-wrap items-center gap-1.5">
          {mode === "live" &&
            spawnable.map((id) => (
              <Button key={id} quiet onClick={() => viewport.current?.send([{ type: "spawn", item_id: id }])}>
                Drop a {words(id)}
              </Button>
            ))}
          {mode === "live" && carton && (
            <Button quiet onClick={() => viewport.current?.send([{ type: "push", body: carton, force: [8 * (Math.random() - 0.3), -6 * Math.random(), 0], duration_s: 0.25 }])}>
              Push the carton
            </Button>
          )}
          <Button quiet onClick={reset}>
            {mode === "edit" ? "Put everything back" : "Start again"}
          </Button>
          <span className="ml-auto text-[11px] text-neutral-500">drag an item or the carton · drag empty space to orbit · scroll to zoom</span>
        </div>
      )}
    </div>
  );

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
        <nav className="label flex items-center gap-1 text-[10px]">
          {STAGES.map((s, i) => (
            <button
              key={s.id}
              onClick={() => go(s.id)}
              disabled={!scene && s.id !== "environment"}
              className={`flex items-center gap-2 rounded-[3px] px-3 py-1.5 disabled:opacity-40 ${s.id === stage ? "bg-ink text-white" : "text-ink/55 enabled:hover:bg-ink/[0.06]"}`}
            >
              <span className="opacity-60">0{i + 1}</span> {s.label}
            </button>
          ))}
        </nav>
        <div className="label flex items-center gap-4 text-[10px] text-neutral-500">
          {live && mode && (
            <span>
              <span className={`mr-1.5 inline-block h-1.5 w-1.5 rounded-full ${connected ? "bg-emerald-500" : "bg-neutral-300"}`} />
              {!connected ? "disconnected" : mode === "edit" ? "layout editor" : `live simulation · ${live.t.toFixed(1)} s`}
            </span>
          )}
          {config && <span>{config.llm ? "Claude" : "rules"} · Keenable · Creem {config.creem_mode}</span>}
        </div>
      </header>

      {stage === "environment" && (
        <div className="grid min-h-0 flex-1 grid-cols-[400px_1fr_340px] grid-rows-[minmax(0,1fr)]">
          <aside className="space-y-3 overflow-y-auto border-r border-black/10 p-3">
            {!brief && (
              <Card tag="Your job" title="Show us the job">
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
            {alerts}
            {brief && <BriefCard brief={brief} built={!!scene} busy={busy} onBuild={() => build(brief)} />}
            {robot && brief && <RobotCardView card={robot} busy={busy} onChoose={(id) => build(brief, id)} />}
            {scene && (
              <Card tag="Layout" title="Put things where they are in your station">
                <Note>The robot is parked and switched off on this page. Drag the items and the shipping carton to where they sit on your packing table. The tote and the robot's base stay where they are for now.</Note>
                <Note>Rebuilding the warehouse from the description or the copilot puts everything back in its starting place.</Note>
                <div className="mt-3">
                  <Button onClick={() => go("practice")}>Continue to practice</Button>
                </div>
              </Card>
            )}
          </aside>
          {window3d}
          <ChatPanel messages={messages} busy={chatBusy} enabled={!!brief} model={config?.llm ?? null} onSend={chat} />
        </div>
      )}

      {stage === "practice" && (
        <div className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-[640px] space-y-3 p-6">
            {alerts}
            <Card tag="Practice" title="Practice runs are not built yet" aside="placeholder">
              <Note>
                This is where your robot's brain will practise on the layout you just arranged{scene ? ` (layout version ${scene.revision}, ${brief?.items.filter((i) => i.accepted).length ?? 0} item types)` : ""}. That step does not exist yet, so nothing is trained here.
              </Note>
              <Note>On the next page the robot is driven by our scripted motion planner instead. We are already running the test suite on your layout; the test report is shown there.</Note>
              <div className="mt-3 flex flex-wrap gap-2">
                <Button quiet onClick={() => go("environment")}>
                  Change the layout
                </Button>
                <Button onClick={() => go("live")}>Watch it work, live</Button>
              </div>
            </Card>
          </div>
        </div>
      )}

      {stage === "live" && (
        <div className="grid min-h-0 flex-1 grid-cols-[400px_1fr] grid-rows-[minmax(0,1fr)]">
          <aside className="space-y-3 overflow-y-auto border-r border-black/10 p-3">
            {alerts}
            <Card tag="Live" title="Watch your robot work">
              <Note>The robot packs your items on the layout you arranged. Drag an item away, drop in new ones or push the carton and it goes after them. It is driven by the scripted motion planner, with assisted grasping, not by a trained brain yet.</Note>
            </Card>
            <ReportCard report={report} />
            <Card tag="Feedback" title="Tell us what should be better">
              <textarea
                value={feedback}
                onChange={(e) => setFeedback(e.target.value)}
                rows={3}
                className="mt-2 block w-full resize-none rounded-[4px] border border-line bg-paper p-2.5 text-sm outline-none focus:border-ink/40"
                placeholder="For example: it drops the cable reels too close to the edge of the carton."
              />
              <Note>Saved with this layout. Nothing acts on it yet: practice runs will read it once they exist.</Note>
              <div className="mt-3">
                <Button quiet onClick={sendFeedback} disabled={!feedback.trim()}>
                  Send feedback
                </Button>
              </div>
            </Card>
            <Card tag="Next" title="Happy with it?">
              <div className="mt-3 flex flex-wrap gap-2">
                <Button quiet onClick={() => go("environment")}>
                  Change the layout
                </Button>
                <Button onClick={() => go("pack")}>Get the Robot Pack</Button>
              </div>
            </Card>
          </aside>
          {window3d}
        </div>
      )}

      {stage === "pack" && (
        <div className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-[640px] space-y-3 p-6">
            {alerts}
            {job && <JobCard job={job} downloadBase={API_URL} />}
            <ReportCard report={report} />
            {quote && credits && config && <CheckoutCard quote={quote} credits={credits} config={config} bom={bom} busy={busy} onBuy={buy} onBuyCredits={buyCredits} onUseCredit={useCredit} />}
            {spec && robot?.params && <SpecCard spec={spec} />}
            <BomCard bom={bom} />
            <div>
              <Button quiet onClick={() => go("live")}>
                Back to the live robot
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
