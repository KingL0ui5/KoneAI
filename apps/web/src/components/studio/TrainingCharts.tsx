import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, type TrainingRun } from "@/lib/api";

type Series = Record<string, [number, number][]>;
const MAX_POINTS = 500;
const POLL_MS = 5000;

const CHARTS: { tag: string; title: string; percent?: boolean; optional?: boolean; note?: ReactNode }[] = [
  {
    tag: "rollout/ep_rew_mean",
    title: "Score per attempt",
    note: "Scores are below zero by design: every step costs a penalty for the distance to the target, so closer to 0 is better.",
  },
  { tag: "eval/mean_reward", title: "Test score", note: "Measured on fresh attempts without exploring." },
  { tag: "eval/success_rate", title: "Success rate", percent: true, optional: true },
  { tag: "rollout/ep_len_mean", title: "Attempt length", note: "Steps per attempt." },
];

/** Merge new points (by step) into the series we already have, keeping at most MAX_POINTS per tag. */
function merge(prev: Series, next: Series): Series {
  const out: Series = { ...prev };
  for (const [tag, points] of Object.entries(next)) {
    const have = out[tag] ?? [];
    const last = have.length ? have[have.length - 1][0] : -Infinity;
    const fresh = points.filter(([step]) => step > last);
    const all = fresh.length ? [...have, ...fresh] : have;
    out[tag] = all.length > MAX_POINTS ? thin(all, MAX_POINTS) : all;
  }
  return out;
}

/** Keep every k-th point (always the last) so long runs stay light to draw. */
function thin(points: [number, number][], max: number): [number, number][] {
  const k = Math.ceil(points.length / max);
  return points.filter((_, i) => i % k === 0 || i === points.length - 1);
}

const fmtStep = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(n >= 1e7 ? 0 : 1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : `${n}`);

function Chart({ title, points, percent, note }: { title: string; points: [number, number][]; percent?: boolean; note?: ReactNode }) {
  const W = 300;
  const H = 120;
  const pad = { l: 40, r: 8, t: 8, b: 18 };
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => (percent ? p[1] * 100 : p[1]));
  const last = ys.length ? ys[ys.length - 1] : null;
  let yMin = ys.length ? Math.min(...ys) : 0;
  let yMax = ys.length ? Math.max(...ys) : 1;
  if (percent) [yMin, yMax] = [0, 100];
  if (yMax - yMin < 1e-9) [yMin, yMax] = [yMin - 1, yMax + 1];
  const xMin = xs.length ? Math.min(...xs) : 0;
  const xMax = xs.length ? Math.max(...xs) : 1;
  const sx = (x: number) => pad.l + ((x - xMin) / Math.max(xMax - xMin, 1)) * (W - pad.l - pad.r);
  const sy = (y: number) => pad.t + (1 - (y - yMin) / (yMax - yMin)) * (H - pad.t - pad.b);
  const path = points.map((p, i) => `${i ? "L" : "M"}${sx(p[0]).toFixed(1)},${sy(ys[i]).toFixed(1)}`).join(" ");
  const fmtY = (v: number) => (percent ? `${Math.round(v)}%` : Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(1));

  return (
    <div className="rounded-[4px] border border-line p-2.5">
      <div className="flex items-baseline justify-between">
        <span className="text-[12px] text-ink">{title}</span>
        <span className="font-mono text-[12px] text-ink">{last === null ? "–" : fmtY(last)}</span>
      </div>
      {points.length < 2 ? (
        <p className="py-8 text-center text-[11px] text-neutral-400">waiting for the first points…</p>
      ) : (
        <svg viewBox={`0 0 ${W} ${H}`} className="mt-1 h-auto w-full" role="img" aria-label={`${title} over practice steps`}>
          {[yMin, (yMin + yMax) / 2, yMax].map((v) => (
            <g key={v}>
              <line x1={pad.l} x2={W - pad.r} y1={sy(v)} y2={sy(v)} stroke="rgb(7 9 16 / 0.07)" />
              <text x={pad.l - 4} y={sy(v) + 3} textAnchor="end" fontSize="9" fill="#999">
                {fmtY(v)}
              </text>
            </g>
          ))}
          <text x={pad.l} y={H - 4} fontSize="9" fill="#999">
            {fmtStep(xMin)}
          </text>
          <text x={W - pad.r} y={H - 4} textAnchor="end" fontSize="9" fill="#999">
            {fmtStep(xMax)} steps
          </text>
          <path d={path} fill="none" stroke="currentColor" strokeWidth="1.6" className="text-accent" />
        </svg>
      )}
      {note && <p className="mt-1 text-[11px] leading-snug text-neutral-500">{note}</p>}
    </div>
  );
}

/**
 * Live training curves for one practice run, polled from the backend every 5 s while the run is active (TensorBoard
 * itself cannot refresh that often). Drawn as plain SVG.
 */
export default function TrainingCharts({ run }: { run: TrainingRun }) {
  const [series, setSeries] = useState<Series>({});
  const [failed, setFailed] = useState(false);
  const runId = useRef(run.run_id);
  const active = run.status === "queued" || run.status === "running" || run.status === "starting";

  // The poll closure needs the latest series without restarting the loop on every update.
  const seriesRef = useRef(series);
  seriesRef.current = series;

  // A new run starts from empty charts.
  useEffect(() => {
    runId.current = run.run_id;
    setSeries({});
    setFailed(false);
  }, [run.run_id]);

  useEffect(() => {
    let stale = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const lastStep = (s: Series) => Math.max(-1, ...Object.values(s).map((pts) => (pts.length ? pts[pts.length - 1][0] : -1)));
    const poll = async () => {
      try {
        const since = lastStep(seriesRef.current);
        const res = await api.trainingScalars(run.run_id, since >= 0 ? since : undefined);
        if (stale || runId.current !== run.run_id) return;
        setSeries((prev) => merge(prev, res.series));
        setFailed(false);
      } catch {
        if (!stale) setFailed(true);
      }
      if (!stale && active) timer = setTimeout(poll, POLL_MS);
    };
    poll(); // once now; keeps polling while active, and runs once more when the run ends (status change)
    return () => {
      stale = true;
      if (timer) clearTimeout(timer);
    };
  }, [run.run_id, active]);

  const charts = CHARTS.filter((c) => !c.optional || (series[c.tag]?.length ?? 0) > 0);
  const empty = Object.values(series).every((pts) => pts.length === 0);

  return (
    <div>
      {empty ? (
        <p className="mt-2 text-[12px] text-neutral-500">{failed ? "Could not load the curves yet; retrying every 5 s." : "The curves appear after the first practice round, usually within a few seconds of the start."}</p>
      ) : (
        <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
          {charts.map((c) => (
            <Chart key={c.tag} title={c.title} points={series[c.tag] ?? []} percent={c.percent} note={c.note} />
          ))}
        </div>
      )}
      <p className="mt-2 text-[11px] text-neutral-400">{active ? "Updates every 5 s." : "Final curves."}</p>
    </div>
  );
}
