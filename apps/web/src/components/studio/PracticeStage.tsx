import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, money, type TrainingAccess, type TrainingPart } from "@/lib/api";
import { replayTraining, smooth, startTraining, TAGS, TENSORBOARD_URL, type ScalarPoint, type TrainingRun } from "@/lib/training";
import { Button } from "./Panels";

const IDLE: TrainingRun = { run: "", status: "idle", step: 0, total_steps: 2_000_000, scalars: {}, placeholder: true };
const card = "rounded-[6px] bg-white shadow-[0_0_0_1px_rgb(12_33_38/0.06)]";
const tiny = "font-mono text-[9px] text-neutral-400";

const fmt = (v: number) => (Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 1 ? v.toFixed(1) : v.toFixed(3));
const fmtStep = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : `${n}`);
const MODE = { live: "live payment", test: "test mode", off: "simulated payment" };
const BETTER = { up: "higher is better", down: "lower is better", none: "" };

function Chart({ tag, hint, better, points, maxStep }: { tag: string; hint: string; better: "up" | "down" | "none"; points: ScalarPoint[]; maxStep: number }) {
  const smoothed = smooth(points);
  const raw = points.map((p) => p[2]);
  const lo = Math.min(...raw);
  const hi = Math.max(...raw);
  const span = hi - lo || 1;
  const path = (values: number[]) =>
    values.map((v, i) => `${i ? "L" : "M"}${((points[i][1] / maxStep) * 100).toFixed(2)} ${(96 - ((v - lo) / span) * 92).toFixed(2)}`).join("");
  return (
    <figure className={`${card} p-3`} title={hint}>
      <figcaption className="flex items-baseline justify-between gap-2">
        <span className="truncate font-mono text-[11px] text-ink">{tag}</span>
        <span className="font-mono text-[11px] text-accent">{points.length ? fmt(smoothed[smoothed.length - 1]) : ""}</span>
      </figcaption>
      <div className="mt-2 flex gap-1.5">
        <div className={`${tiny} flex w-8 flex-col justify-between text-right`}>
          <span>{points.length ? fmt(hi) : ""}</span>
          <span>{points.length ? fmt(lo) : ""}</span>
        </div>
        <div className="relative h-[150px] flex-1">
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 h-full w-full">
            {[4, 50, 96].map((y) => (
              <line key={y} x1="0" x2="100" y1={y} y2={y} className="stroke-line" strokeWidth="1" vectorEffect="non-scaling-stroke" />
            ))}
            {points.length > 0 && (
              <>
                <path d={path(raw)} fill="none" className="stroke-ink/15" strokeWidth="1" vectorEffect="non-scaling-stroke" />
                <path d={path(smoothed)} fill="none" className="stroke-accent" strokeWidth="1.75" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
              </>
            )}
          </svg>
          {!points.length && <span className={`${tiny} absolute inset-0 flex items-center justify-center`}>no data yet</span>}
        </div>
      </div>
      <div className={`${tiny} mt-1 flex justify-between pl-[38px]`}>
        <span>0</span>
        <span>{BETTER[better]}</span>
        <span>{fmtStep(maxStep)}</span>
      </div>
    </figure>
  );
}

type Props = {
  sceneId: string;
  revision: number;
  itemNames: string[];
  autoStart?: boolean;
  access: TrainingAccess | null; // null while the backend is still being asked
  accessFailed?: boolean;
  onUnlock: (part: TrainingPart) => Promise<void>;
  onBypass: (part: TrainingPart) => Promise<void>;
  onRetry: () => void;
  onBack: () => void;
  onNext: () => void;
  alerts?: ReactNode;
};

export default function PracticeStage({ sceneId, revision, itemNames, autoStart, access, accessFailed, onUnlock, onBypass, onRetry, onBack, onNext, alerts }: Props) {
  const [run, setRun] = useState<TrainingRun>(IDLE);
  const [paying, setPaying] = useState(false);
  const unlocked = !!access?.compute.unlocked; // compute fee paid: training may run
  const canRun = !!access?.result.unlocked; // result fee paid: inference may run
  const result = access?.result;
  const eur = (cents: number) => money(cents, "EUR");
  const stopRef = useRef<((stopRun?: boolean) => void) | null>(null);
  const [hardware, setHardware] = useState<string | null>(null); // "8x NVIDIA RTX PRO 6000 (96 GB) on Verda"
  useEffect(() => {
    let live = true;
    api.trainingInfo().then((i) => live && setHardware(i.hardware?.label ?? null)).catch(() => {});
    return () => {
      live = false;
    };
  }, [run.status]); // asked again when a run starts or ends: the worker may have been created meanwhile

  const start = () => {
    stopRef.current?.();
    if (!access?.bypass) return void (stopRef.current = startTraining(sceneId, setRun));
    // Demo mode: no new GPU run. A finished practice run is replayed in ten seconds; without one, a real run starts.
    let cancelled = false;
    stopRef.current = () => void (cancelled = true);
    replayTraining(sceneId, setRun).then(
      (stopReplay) => !cancelled && (stopRef.current = stopReplay ?? startTraining(sceneId, setRun)),
      () => !cancelled && (stopRef.current = startTraining(sceneId, setRun)),
    );
  };
  const stop = () => {
    stopRef.current?.(true); // stops the run on the GPU machine; leaving the page does not
    setRun((r) => ({ ...r, status: "idle" }));
  };
  const pay = (part: TrainingPart, how = onUnlock) => {
    setPaying(true);
    how(part).finally(() => setPaying(false));
  };
  const skip = (part: TrainingPart) =>
    access?.bypass && (
      <Button quiet onClick={() => pay(part, onBypass)} disabled={paying}>
        Skip payment (demo)
      </Button>
    );
  // Arriving from the "Start training" button (or back from the payment) begins the run straight away, once unlocked.
  useEffect(() => {
    if (autoStart && unlocked) start();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoStart, unlocked]);
  useEffect(() => () => stopRef.current?.(), []);
  const status = accessFailed ? "Unavailable" : !access ? "Checking" : !unlocked ? "Locked" : run.status === "running" ? "Training" : run.status === "done" ? "Finished" : run.step ? "Stopped" : "Idle";

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="mx-auto max-w-[980px] p-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="label text-[10px] text-accent">Training</p>
            <h2 className="mt-1 text-[22px] tracking-tight text-ink">Train the robot on your bench</h2>
            <p className="mt-1 text-[13px] text-neutral-500">
              Layout version {revision}
              {itemNames.length > 0 && `: ${itemNames.join(", ")}`}
            </p>
            <p className="mt-1 max-w-[560px] text-[12px] leading-relaxed text-neutral-500">
              Practice runs teach your robot's brain to pick up your items and place them, in your own scene with the layout you saved.
            </p>
            {hardware && <p className="mt-1 font-mono text-[11px] text-neutral-400">Runs on {hardware}</p>}
          </div>
          <div className="flex items-center gap-2">
            <span className="label mr-2 flex items-center gap-1.5 text-[10px] text-neutral-500">
              <span className={`h-1.5 w-1.5 rounded-full ${run.status === "idle" ? "bg-neutral-300" : "bg-accent"} ${run.status === "running" ? "animate-pulse" : ""}`} />
              {status}
            </span>
            {unlocked && run.status === "idle" && <Button quiet onClick={onBack}>Back</Button>}
            {unlocked && run.status === "idle" && <Button onClick={start}>Start training</Button>}
            {unlocked && run.status === "running" && <Button quiet onClick={stop}>Stop</Button>}
            {unlocked && run.status === "done" && <Button quiet onClick={start}>Train again</Button>}
            {canRun && run.status === "done" && <Button onClick={onNext}>Run inference</Button>}
            {accessFailed && <Button quiet onClick={onRetry}>Check again</Button>}
          </div>
        </div>

        <div className="mt-5 h-[3px] overflow-hidden rounded-full bg-line">
          <div className="h-full bg-accent transition-[width] duration-300" style={{ width: `${(run.step / run.total_steps) * 100}%` }} />
        </div>
        <div className="mt-1.5 flex items-center justify-between font-mono text-[10px] text-neutral-500">
          <span>
            step {run.step.toLocaleString("en-US")} of {run.total_steps.toLocaleString("en-US")}
          </span>
          <span className="flex gap-4">
            {(run.tensorboard_url ?? TENSORBOARD_URL) && (
              <a href={(run.tensorboard_url ?? TENSORBOARD_URL)!} target="_blank" rel="noopener" className="underline decoration-line underline-offset-2 hover:text-accent">
                Open TensorBoard
              </a>
            )}
            {canRun && (
              <button onClick={onNext} className="underline decoration-line underline-offset-2 hover:text-accent">
                Skip to inference
              </button>
            )}
          </span>
        </div>

        {run.phase === "starting" && <p className="mt-2 text-[12px] text-neutral-500">Starting the GPU machine. The first start takes a few minutes; later runs begin right away.</p>}
        {run.phase === "queued" && <p className="mt-2 text-[12px] text-neutral-500">Waiting for a free slot on the GPU machine.</p>}
        {run.error && <p className="mt-2 text-[12px] text-accent">{run.error}</p>}
        {alerts && <div className="mt-4 space-y-1.5">{alerts}</div>}
        {access && !unlocked && (
          <section className={`${card} mt-4 grid overflow-hidden md:grid-cols-[260px_1fr]`}>
            <div className="lab-panel p-4 text-white">
              <div className="flex items-center justify-between">
                <span className="label text-[10px] text-aqua">Compute fee</span>
                <span className="label text-[9px] text-white/60">{MODE[access.creem_mode]}</span>
              </div>
              <h3 className="mt-3 text-[30px] leading-none tracking-tight tabular-nums">{access.compute.price ? eur(access.compute.price) : "Free"}</h3>
              <p className="mt-3 text-[12px] leading-relaxed text-white/70">
                {access.compute.cache_hit ? "We already have practice runs for this setup, so there is no GPU time to pay for." : `Covers about ${access.compute.est_gpu_minutes} GPU minutes of practice runs.`}
              </p>
            </div>
            <div className="p-4">
              <h3 className="text-[16px] tracking-tight text-ink">Training is paid in two parts</h3>
              <p className="mt-2 text-[13px] leading-relaxed text-neutral-500">
                Describing your job and arranging the layout is free. The compute fee is paid now and covers the GPU time of the practice runs for this packing station. The result fee comes afterwards and
                only if your robot passes its test report on your layout: between {eur(access.result.range[0])} and {eur(access.result.range[1])}, depending on how far above the pass marks it scores. It
                opens the screen where you watch the robot run. If the report is not passed, there is no result fee.
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                <Button onClick={() => pay("compute")} disabled={paying}>
                  {access.compute.price ? `Pay compute fee · ${eur(access.compute.price)}` : "Start training"}
                </Button>
                {skip("compute")}
                <Button quiet onClick={onBack}>
                  Back
                </Button>
              </div>
              <p className="label mt-3 text-[9px] text-neutral-400">Payments by Creem, merchant of record</p>
            </div>
          </section>
        )}
        {access && result && unlocked && !canRun && (
          <section className={`${card} mt-4 grid overflow-hidden md:grid-cols-[260px_1fr]`}>
            <div className="lab-panel p-4 text-white">
              <div className="flex items-center justify-between">
                <span className="label text-[10px] text-aqua">Result fee</span>
                <span className="label text-[9px] text-white/60">{MODE[access.creem_mode]}</span>
              </div>
              <h3 className="mt-3 text-[30px] leading-none tracking-tight tabular-nums">{result.status === "passed" && result.price != null ? eur(result.price) : result.status === "not_passed" ? eur(0) : "--"}</h3>
              <p className="mt-3 text-[12px] leading-relaxed text-white/70">Only charged for a passed test report.</p>
            </div>
            <div className="p-4">
              <h3 className="text-[16px] tracking-tight text-ink">
                {result.status === "passed" ? "Your robot passed its test report" : result.status === "not_passed" ? "Not passed, so nothing to pay" : "Testing your robot on this layout"}
              </h3>
              <p className="mt-2 text-[13px] leading-relaxed text-neutral-500">
                {result.status === "passed"
                  ? `On average it scored ${result.points_above} percentage points above the pass marks, which sets the result fee. Paying it opens the screen where you watch the robot run on your layout. The score comes from the simulation test report.`
                  : result.status === "not_passed"
                    ? "This layout did not pass its simulation test report, so there is no result fee. Change the layout and train again."
                    : "The test report for this layout is still running. The result fee is set when it is in."}
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                {result.status === "passed" && result.price != null && (
                  <Button onClick={() => pay("result")} disabled={paying}>
                    Pay result fee · {eur(result.price)}
                  </Button>
                )}
                {skip("result")}
                {result.status === "testing" ? (
                  <Button quiet onClick={onRetry}>
                    Check again
                  </Button>
                ) : (
                  <Button quiet onClick={onBack}>
                    Change the layout
                  </Button>
                )}
              </div>
              <p className="label mt-3 text-[9px] text-neutral-400">Payments by Creem, merchant of record</p>
            </div>
          </section>
        )}

        {canRun && run.status === "done" && (
          <div className="mt-4 flex items-center justify-between gap-4 rounded-[6px] bg-white px-4 py-3 shadow-[0_0_0_1px_rgb(12_156_140/0.35)]">
            <p className="text-sm">Training finished. Next, watch the robot run on your bench.</p>
            <Button onClick={onNext}>Run inference</Button>
          </div>
        )}
        {run.replay_of && (
          <p className="mt-4 rounded-[6px] bg-ice px-3 py-2 text-[12px] leading-relaxed text-ink/80">
            <span className="label mr-2 text-[9px]">Replay.</span>
            These are the curves of the practice run made on {new Date(run.replay_of).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })} on the GPU machine, shown again in ten seconds.
          </p>
        )}
        {run.placeholder && (
          <p className="mt-4 rounded-[6px] bg-ice px-3 py-2 text-[12px] leading-relaxed text-ink/80">
            <span className="label mr-2 text-[9px]">Placeholder data.</span>
            Training is not connected yet; these curves are synthetic and show what the TensorBoard metrics will look like.
          </p>
        )}

        <div className="mt-4 grid grid-cols-2 gap-3">
          {TAGS.slice(0, 2).map(({ tag, title, hint }) => {
            const points = run.scalars[tag] ?? [];
            return (
              <div key={tag} className={`${card} p-4`}>
                <p className="label text-[9px] text-neutral-400">{title}</p>
                <p className="mt-1 flex items-baseline gap-2">
                  <span className="text-[30px] leading-none tracking-tight text-ink tabular-nums">{points.length ? fmt(smooth(points)[points.length - 1]) : "--"}</span>
                  {run.placeholder && points.length > 0 && <span className="label rounded-[3px] bg-ice px-1.5 py-0.5 text-[8px] text-neutral-500">placeholder</span>}
                </p>
                <p className="mt-1.5 text-[12px] text-neutral-500">{hint}</p>
              </div>
            );
          })}
        </div>

        <div className="mt-3 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {TAGS.map(({ tag, hint, better }) => (
            <Chart key={tag} tag={tag} hint={hint} better={better} points={run.scalars[tag] ?? []} maxStep={run.total_steps} />
          ))}
        </div>
      </div>
    </div>
  );
}
