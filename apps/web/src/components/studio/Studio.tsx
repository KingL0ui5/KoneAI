import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { accountId, api, words, type Bom, type Brief, type ChatMessage, type Config, type Credits, type Job, type Quote, type Report, type Scene, type SceneBundle, type ServoSpec, type Session, type TrainingAccess, type TrainingPart } from "@/lib/api";
import type { Asset } from "@/lib/assets";
import type { Suggestion } from "@/lib/assets";
import type { SimManifest, SimStatus } from "@/lib/sim";
import { STAGES, type Stage } from "@/lib/stages";
import { wetlab } from "@/lib/wetlab";
import { DEFAULT_ROBOT_ID, type Robot } from "@/lib/robots";
import AssetMenu from "./AssetMenu";
import ChatPanel from "./ChatPanel";
import PolicyPanel from "./PolicyPanel";
import LiveViewport, { type ViewportHandle } from "./LiveViewport";
import { Button } from "./Panels";
import PracticeStage from "./PracticeStage";
import RobotPicker from "./RobotPicker";
import SummaryStage from "./SummaryStage";
import TestPanel from "./TestPanel";

type Live = SimStatus & { t: number };

/**
 * The customer flow in four stages. Environment: the environment is built from the prompt and arranged while the
 * robot is parked. Training: RL practice runs on the GPU worker (PracticeStage, real curves via lib/training.ts). Test: watch the robot work on that layout,
 * add test cases and feedback. Summary: test report, Robot Pack and pricing.
 */
export default function Studio({ simId, initialStage = "environment", initialPrompt }: { simId: string; initialStage?: Stage; initialPrompt?: string }) {
  const [stage, setStage] = useState<Stage>(initialStage);
  const [config, setConfig] = useState<Config | null>(null);
  const [brief, setBrief] = useState<Brief | null>(null);
  const [scene, setScene] = useState<Scene | null>(null);
  const [session, setSession] = useState<Session | null>(null);
  const [live, setLive] = useState<Live | null>(null);
  const [connected, setConnected] = useState(false);
  const [protocolTitle, setProtocolTitle] = useState<string | null>(null); // a studio opened from a protocol links back to it by title
  useEffect(() => {
    if (simId.startsWith("p_")) wetlab.get(simId).then((b) => setProtocolTitle(b.protocol.title), () => {});
  }, [simId]);
  const [headerSlot] = useState(() => document.getElementById("header-status")); // the site header shows the stage and the sim status
  const [spawnable, setSpawnable] = useState<string[]>([]);
  const [carton, setCarton] = useState<string | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [spec, setSpec] = useState<ServoSpec | null>(null);
  const [bom, setBom] = useState<Bom | null>(null);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [credits, setCredits] = useState<Credits | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [access, setAccess] = useState<TrainingAccess | null>(null); // null until the backend has answered
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const [robots, setRobots] = useState<string[]>([DEFAULT_ROBOT_ID]); // the arms the simulation can run
  const [swapping, setSwapping] = useState(false);
  const [suggestedRobot, setSuggestedRobot] = useState<{ id: string; reason: string } | null>(null); // the arm picked for the job
  const [autoTrain, setAutoTrain] = useState(false); // the Environment's "Start training" button was pressed
  const [chatBusy, setChatBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const viewport = useRef<ViewportHandle>(null);
  const moved = useRef(false); // something was dragged in the Environment stage and is not saved yet
  const started = useRef(false);
  const [accessFailed, setAccessFailed] = useState(false);
  const [accessTry, setAccessTry] = useState(0);
  const paid = useRef<TrainingPart | null>(null); // came back from a training checkout (?training=1 or ?result=1)
  const locked = accessFailed || (!!access && !access.result.unlocked); // the live session opens with the result fee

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
          const read = await api.brief(text);
          setBrief(read);
          // Straight to the environment: no separate page to read and confirm first.
          if (read.items.some((i) => i.accepted)) open(await api.buildScene(read, simId, text));
        } finally {
          setBusy(false);
        }
      }),
    [guard, open, simId],
  );

  const build = useCallback(
    (from: Brief) =>
      guard(async () => {
        setBusy(true);
        try {
          open(await api.buildScene(from, simId, localStorage.getItem(`kone_prompt_${simId}`) ?? undefined));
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
      // Inference opens once training is paid for: until then it leads to the Training stage, where the paywall is.
      const to = next === "live" && locked ? "practice" : next;
      const url = `/studio/${simId}${STAGES.find((s) => s.id === to)!.path}`;
      if (to !== "practice") setAutoTrain(false);
      setStage(to);
      if (push && to === next) history.pushState(null, "", url);
      else if (to !== next) history.replaceState(null, "", url);
    });
  /** Put another arm in the scene. What was dragged is saved first, so the new revision keeps the layout. */
  const swapRobot = (robot: Robot) =>
    guard(async () => {
      if (!scene || swapping || robot.id === (scene.robot?.model ?? DEFAULT_ROBOT_ID)) return;
      setSwapping(true);
      let saved: SceneBundle | undefined;
      try {
        const poses = moved.current ? viewport.current?.layout() : undefined;
        if (poses && Object.keys(poses).length) saved = await api.saveLayout(scene.scene_id, poses);
        open(await api.setRobot(scene.scene_id, robot.id));
      } catch (e) {
        if (saved) open(saved); // the swap failed after the layout was saved: keep the saved layout
        throw e;
      } finally {
        setSwapping(false);
      }
    });
  /** The suggestion for the job arrived: its labware is put on the empty bench straight away, then
   *  the suggested arm is offered. Pieces the bench has no room for are left in the menu. */
  const placed = useRef(false); // the job's labware has been put on the bench during this page load
  const applySuggestion = async (found: Suggestion) => {
    const id = scene?.scene_id;
    // Once per page load, and only onto an empty bench: a scene rebuilt from its prompt starts empty again.
    if (id && !placed.current && !benchLabware.length) {
      placed.current = true;
      let last: SceneBundle | undefined;
      for (const a of found.assets) {
        if (!a.spec) continue;
        try {
          last = await api.addLabware(id, { spec: a.spec, name: a.name, source_url: a.source_url ?? null });
        } catch {
          break; // the bench is full or has no free spot left
        }
      }
      if (last) open(last);
    }
    setSuggestedRobot(found.robot);
  };

  // The suggested arm becomes the scene's arm once, unless the customer has already chosen one themselves.
  const sceneRobot = scene?.robot?.model;
  useEffect(() => {
    if (!scene || scene.robot?.suggested || !suggestedRobot || swapping || !robots.includes(suggestedRobot.id)) return; // the backend already chose the arm
    if (localStorage.getItem(`kone_robot_chosen_${simId}`)) return;
    localStorage.setItem(`kone_robot_chosen_${simId}`, "suggested");
    if (suggestedRobot.id !== sceneRobot) void swapRobot({ id: suggestedRobot.id } as Robot);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [suggestedRobot, robots, scene?.scene_id]);
  /** A change to the labware on the bench. What was dragged is saved first, so the new revision keeps the layout. */
  const changeLabware = async (change: (scene_id: string) => Promise<SceneBundle>) => {
    if (!scene) return;
    let saved: SceneBundle | undefined;
    try {
      const poses = moved.current ? viewport.current?.layout() : undefined;
      if (poses && Object.keys(poses).length) saved = await api.saveLayout(scene.scene_id, poses);
      open(await change(scene.scene_id));
    } catch (e) {
      if (saved) open(saved); // the change failed after the layout was saved: keep the saved layout
      throw e;
    }
  };
  /** Put a piece of labware in the scene. A failure is thrown to the asset menu, which shows it in its panel. */
  const importLabware = async (asset: Asset, at: { clientX: number; clientY: number } | null) => {
    const spec = asset.spec;
    if (!spec) return;
    setError("");
    const pos = at ? (viewport.current?.tablePoint(at.clientX, at.clientY) ?? undefined) : undefined;
    await changeLabware((id) => api.addLabware(id, { spec, name: asset.name, source_url: asset.source_url ?? null, pos }));
  };
  const removeLabware = (instance_id: string) => guard(() => changeLabware((id) => api.removeLabware(id, instance_id)));
  const goRef = useRef(go);
  goRef.current = go;

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const query = new URLSearchParams(location.search);
    history.replaceState(null, "", location.pathname);
    window.addEventListener("popstate", () => goRef.current(STAGES.find((s) => `/studio/${simId}${s.path}` === location.pathname)?.id ?? "environment", false));
    guard(async () => setConfig(await api.config()));
    paid.current = query.get("training") === "1" ? "compute" : query.get("result") === "1" ? "result" : null;
    api
      .robots()
      .then((r) => setRobots(r.robots))
      .catch(() => {}); // an older backend: only the built-in arm
    if (query.get("job")) pollJob(query.get("job")!);
    if (query.get("credits")) guard(async () => setNotice(`Payment confirmed by Creem. You now have ${(await api.credits(accountId())).credits} layout-change credits.`));
    if (initialPrompt) return void readPrompt(initialPrompt);
    // Returning to a saved studio (a reload, a later stage's link, or the Creem checkout): restore it.
    api
      .scene(simId)
      .then(open)
      .catch(() => void (initialStage !== "environment" && goRef.current("environment"))); // nothing built yet: the later stages have nothing to show
  }, [simId, initialStage, initialPrompt, guard, open, pollJob, readPrompt]);

  const sceneKey = scene && `${scene.scene_id}:${scene.revision}`;
  // What this studio has paid for and what each part costs. The result fee follows the test report, so ask again
  // when the report arrives. Back from a checkout: confirm it, and start the run after the compute fee.
  const sceneId = scene?.scene_id;
  useEffect(() => {
    if (!sceneId) return;
    let stale = false;
    api.trainingAccess(sceneId, accountId()).then(
      (a) => {
        if (stale) return;
        setAccess(a);
        setAccessFailed(false);
        const part = paid.current;
        if (!part) return;
        paid.current = null;
        const what = part === "compute" ? "Training is unlocked." : "You can now watch your robot run.";
        setNotice(!a[part].unlocked ? "Your payment has not been confirmed yet. Use Check again in a moment." : `${a[part].method === "dev_simulated" ? "Simulated payment." : "Payment confirmed."} ${what}`);
        if (part === "compute" && a.compute.unlocked) setAutoTrain(true);
      },
      (e) => {
        if (stale) return;
        setAccessFailed(true);
        setError(e instanceof Error ? e.message : String(e));
      },
    );
    return () => {
      stale = true;
    };
  }, [sceneId, sceneKey, report, accessTry]);
  // Opened on Inference (a link, a reload, back/forward) while locked: show the Training stage instead.
  useEffect(() => {
    if (locked && stage === "live") goRef.current("live", false);
  }, [locked, stage]);

  // The 3D window. Environment: an "edit" session, the arm is parked. Live: the controller runs, once training is unlocked. Otherwise none.
  const mode = stage === "environment" ? "edit" : stage === "live" && access?.result.unlocked ? "live" : null;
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
        const out = await api.briefChat(brief, history, scene?.scene_id);
        setMessages([...history, { role: "assistant", content: out.reply, changed: out.changed }]);
        if (out.changed) {
          setBrief(out.brief);
          if (out.brief.items.some((i) => i.accepted)) await build(out.brief);
        } else if (out.scene) {
          // The chat put labware on the bench: keep what was dragged, as changeLabware does.
          const poses = moved.current ? viewport.current?.layout() : undefined;
          open(poses && Object.keys(poses).length ? await api.saveLayout(out.scene.scene.scene_id, poses) : out.scene);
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
  const unlock = (part: TrainingPart) => guard(async () => void (location.href = (await api.trainingCheckout(simId, accountId(), part)).checkout_url));
  const bypass = (part: TrainingPart) =>
    guard(async () => {
      await api.trainingBypass(simId, accountId(), part);
      setNotice(part === "compute" ? "Payment skipped (demo). Training is unlocked." : "Payment skipped (demo). You can now watch your robot run.");
      if (part === "compute") setAutoTrain(true);
      setAccessTry((n) => n + 1);
    });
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
  const onDrag = useCallback(() => void (moved.current = true), []);
  const reset = () => {
    viewport.current?.send([{ type: "reset" }]);
    moved.current = false;
  };

  const benchLabware = (scene?.objects ?? [])
    .filter((o) => o.asset_id === "labware")
    .map((o) => ({ instance_id: o.instance_id, name: o.params?.name ?? o.params?.spec?.name ?? "Labware", source_url: o.params?.source_url ?? null }));
  // The first description of the job, kept per studio so suggestions survive a reload.
  const jobPrompt = initialPrompt ?? localStorage.getItem(`kone_prompt_${simId}`) ?? "";
  if (initialPrompt) localStorage.setItem(`kone_prompt_${simId}`, initialPrompt);
  const itemNames = brief?.items.filter((i) => i.accepted).map((i) => words(i.item_id)) ?? [];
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
          <div className="rounded-[6px] border border-dashed border-ink/15 px-6 py-4 text-center text-sm text-neutral-500">{busy ? "Building your environment…" : "Describe the job below and your environment is built here"}</div>
        </div>
      )}
      {live && (
        <div className="pointer-events-none absolute left-3 top-3 rounded-xl border border-black/10 bg-white/90 px-3.5 py-2.5 backdrop-blur">
          {mode === "edit" ? (
            <>
              <div className="text-[19px] tracking-tight">Arrange your station</div>
              <div className="label mt-0.5 text-[10px] text-neutral-500">robot: parked · drag items to arrange · drag empty space to orbit</div>
            </>
          ) : (
            <>
              {live.protocol ? (
                <>
                  <div className="text-[19px] tracking-tight">
                    transfer {Math.min(live.protocol.k + 1, live.protocol.n)} of {live.protocol.n} · {live.phase === "aspirate" || live.phase === "to_tube" ? "aspirate from tube" : "dispense into well"} {live.protocol.slot ?? ""}
                  </div>
                  <div className="label mt-0.5 text-[10px] text-neutral-500">
                    {live.protocol.scripted ? "scripted controller" : "learned policy (RL)"} · tip error {live.protocol.tip_error_mm != null ? live.protocol.tip_error_mm.toFixed(1) : "–"} mm · {live.protocol.reached} reached
                    {live.protocol.missed ? ` · ${live.protocol.missed} missed` : ""}
                  </div>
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
            </>
          )}
        </div>
      )}
      {live && mode === "live" && (
        <div className="absolute bottom-3 left-3 right-[364px] flex flex-wrap items-center gap-1.5">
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
            Start again
          </Button>
        </div>
      )}
    </div>
  );

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {headerSlot &&
        createPortal(
          <>
            {simId.startsWith("p_") && (
              <a href={`/protocol?id=${simId}`} title="Back to the protocol and the robot run" className="max-w-[260px] truncate normal-case tracking-normal hover:text-accent">
                ← {protocolTitle ?? "Protocol"}
              </a>
            )}
            <span className="text-ink/60">{STAGES.find((x) => x.id === stage)!.label}</span>
            {live && mode && (
              <span>
                <span className={`mr-1.5 inline-block h-1.5 w-1.5 rounded-full ${connected ? "bg-emerald-500" : "bg-neutral-300"}`} />
                {!connected ? "disconnected" : mode === "edit" ? "layout editor" : `live simulation · ${live.t.toFixed(1)} s`}
              </span>
            )}
          </>,
          headerSlot,
        )}

      {stage === "environment" && (
        <div className="relative grid min-h-0 flex-1 grid-rows-[minmax(0,1fr)]">
          {window3d}
          {scene && <AssetMenu suggestFor={itemNames} prompt={jobPrompt} onSuggestion={applySuggestion} onImport={importLabware} imported={benchLabware} onRemove={removeLabware} />}
          {scene && (
            <div className="absolute left-3 top-[84px] z-30 max-w-[340px]">
              <RobotPicker
                value={scene.robot?.model ?? DEFAULT_ROBOT_ID}
                available={robots}
                busy={swapping}
                suggested={scene.robot?.suggested ?? suggestedRobot}
                onChange={(r) => {
                  localStorage.setItem(`kone_robot_chosen_${simId}`, "1"); // the customer's own choice is never overridden
                  swapRobot(r);
                }}
              />
            </div>
          )}
          {brief && (
            <div className="absolute right-3 top-3 flex max-w-[45%] flex-wrap justify-end gap-1.5">
              {brief.items.map((i) => (
                <span
                  key={i.item_id}
                  title={i.accepted ? `${Math.round(i.mass_kg * 1000)} g${i.mass_estimated ? " (estimated)" : ""}` : `Left out: ${i.reject_reason}`}
                  className={`label rounded-[3px] bg-white/90 px-2 py-1 text-[9px] backdrop-blur ${i.accepted ? "text-ink/70" : "text-accent line-through"}`}
                >
                  {words(i.item_id)} · {i.size_m.map((x) => +(x * 100).toFixed(1)).join("×")} cm
                </span>
              ))}
            </div>
          )}
          <div className="pointer-events-none absolute inset-x-0 top-3 mx-auto w-full max-w-[520px] space-y-1.5 px-3">{alerts}</div>
          <div className="pointer-events-none absolute inset-x-0 bottom-0 z-40 flex items-end justify-center gap-2 px-4 pb-20">
            <div className="pointer-events-auto flex w-[190px] justify-end">
              {scene && (
                <Button quiet onClick={reset}>
                  Put back
                </Button>
              )}
            </div>
            <div className="pointer-events-auto flex min-w-0 flex-1 justify-center">
              <ChatPanel messages={messages} busy={chatBusy || busy} ready={!!brief} model={config?.llm ?? null} onSend={brief ? chat : readPrompt} />
            </div>
            <div className="pointer-events-auto flex w-[190px]">
              {scene && (
                <Button
                  onClick={() => {
                    setAutoTrain(true);
                    go("practice");
                  }}
                >
                  Start training
                </Button>
              )}
            </div>
          </div>
        </div>
      )}

      {stage === "practice" && (
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
          <PracticeStage sceneId={simId} revision={scene?.revision ?? 0} itemNames={itemNames} autoStart={autoTrain} access={access} accessFailed={accessFailed} onUnlock={unlock} onBypass={bypass} onRetry={() => setAccessTry((n) => n + 1)} onBack={() => go("environment")} onNext={() => go("live")} alerts={alerts} />
        </div>
      )}

      {stage === "live" && (
        <div className="relative grid min-h-0 flex-1 grid-rows-[minmax(0,1fr)]">
          {window3d}
          <div className="pointer-events-none absolute left-1/2 top-3 w-full max-w-[420px] -translate-x-1/2 space-y-1.5 px-3">{alerts}</div>
          {!live?.protocol && (
          <div className="absolute left-3 top-3 z-30 max-h-[calc(100%-24px)] w-[380px] space-y-3 overflow-y-auto">
            <PolicyPanel sceneId={simId} onError={setError} onPractice={() => go("practice")} />
          </div>
          )}
          <TestPanel sceneId={simId} brief={brief} report={report} live={live} llm={config?.llm ?? null} onRetrain={() => {
              setAutoTrain(true);
              go("practice");
            }} onNext={() => go("pack")} />
        </div>
      )}

      {stage === "pack" && (
        <SummaryStage simId={simId} report={report} quote={quote} credits={credits} config={config} bom={bom} spec={spec} job={job} busy={busy} onBuy={buy} onBuyCredits={buyCredits} onUseCredit={useCredit} onBack={() => go("live")} alerts={alerts} />
      )}
    </div>
  );
}
