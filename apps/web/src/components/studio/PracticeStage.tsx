import { useEffect, useRef, useState } from "react";
import { smooth, startTraining, TAGS, TENSORBOARD_URL, type ScalarPoint, type TrainingRun } from "@/lib/training";
import { Button } from "./Panels";

const IDLE: TrainingRun = { run: "", status: "idle", step: 0, total_steps: 2_000_000, scalars: {}, placeholder: true };
const card = "rounded-[6px] bg-white shadow-[0_0_0_1px_rgb(12_33_38/0.06)]";
const tiny = "font-mono text-[9px] text-neutral-400";

const fmt = (v: number) => (Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 1 ? v.toFixed(1) : v.toFixed(3));
const fmtStep = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : `${n}`);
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

export default function PracticeStage({ sceneId, revision, itemNames, autoStart, onBack, onNext }: { sceneId: string; revision: number; itemNames: string[]; autoStart?: boolean; onBack: () => void; onNext: () => void }) {
  const [run, setRun] = useState<TrainingRun>(IDLE);
  const stopRef = useRef<(() => void) | null>(null);

  const start = () => {
    stopRef.current?.();
    stopRef.current = startTraining(sceneId, setRun);
  };
  const stop = () => {
    stopRef.current?.();
    setRun((r) => ({ ...r, status: "idle" }));
  };
  // Arriving from the "Start training" button begins the run straight away.
  useEffect(() => {
    if (autoStart) start();
    return () => stopRef.current?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const status = run.status === "running" ? "Training" : run.status === "done" ? "Finished" : run.step ? "Stopped" : "Idle";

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
          </div>
          <div className="flex items-center gap-2">
            <span className="label mr-2 flex items-center gap-1.5 text-[10px] text-neutral-500">
              <span className={`h-1.5 w-1.5 rounded-full ${run.status === "idle" ? "bg-neutral-300" : "bg-accent"} ${run.status === "running" ? "animate-pulse" : ""}`} />
              {status}
            </span>
            {run.status === "idle" && <Button quiet onClick={onBack}>Back</Button>}
            {run.status === "idle" && <Button onClick={start}>Start training</Button>}
            {run.status === "running" && <Button quiet onClick={stop}>Stop</Button>}
            {run.status === "done" && <Button quiet onClick={start}>Train again</Button>}
            {run.status === "done" && <Button onClick={onNext}>Run inference</Button>}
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
            {TENSORBOARD_URL && (
              <a href={TENSORBOARD_URL} target="_blank" rel="noopener" className="underline decoration-line underline-offset-2 hover:text-accent">
                Open TensorBoard
              </a>
            )}
            <button onClick={onNext} className="underline decoration-line underline-offset-2 hover:text-accent">
              Skip to inference
            </button>
          </span>
        </div>

        {run.status === "done" && (
          <div className="mt-4 flex items-center justify-between gap-4 rounded-[6px] bg-white px-4 py-3 shadow-[0_0_0_1px_rgb(12_156_140/0.35)]">
            <p className="text-sm">Training finished. Next, watch the robot run on your bench.</p>
            <Button onClick={onNext}>Run inference</Button>
          </div>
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
