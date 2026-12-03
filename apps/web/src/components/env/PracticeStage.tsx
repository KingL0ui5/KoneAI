import { useEffect, useRef, useState } from "react";
import { api, type Job } from "@/lib/api";
import { useEnv } from "@/lib/warehouse/store";
import { StageLayout } from "./EnvWorkspace";
import { primaryButton, Row, Section, Spinner } from "./ui";
import WarehouseViewport, { type View } from "./WarehouseViewport";

const EPISODES = [60, 120, 240];
const TEST_LABELS: Record<string, string> = { nominal: "Undisturbed", disturbed: "Items shoved and knocked off" };

function Chart({ job }: { job: Job | null }) {
  const pts = (job?.progress ?? []).filter((p) => p.stage === "tuning" && p.best_reward !== undefined);
  if (!pts.length) return <span className="label absolute inset-0 flex items-center justify-center text-[10px] text-ink/40">{job ? "Starting…" : "No practice run yet"}</span>;
  const all = pts.flatMap((p) => [p.best_reward!, p.mean_reward!]);
  const lo = Math.min(...all, 0);
  const hi = Math.max(...all, 1);
  const line = (key: "best_reward" | "mean_reward") => pts.map((p, i) => `${pts.length > 1 ? (i / (pts.length - 1)) * 200 : 100},${96 - ((p[key]! - lo) / (hi - lo)) * 90}`).join(" ");
  return (
    <svg viewBox="0 0 200 100" preserveAspectRatio="none" className="absolute inset-0 h-full w-full">
      {[25, 50, 75].map((y) => (
        <line key={y} x1="0" x2="200" y1={y} y2={y} stroke="#07091010" />
      ))}
      <polyline points={line("mean_reward")} fill="none" stroke="#6f8dff" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
      <polyline points={line("best_reward")} fill="none" stroke="#ff4f2e" strokeWidth="2" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/** Stage 2: real randomised practice runs on the backend tune the motion planner, then a fixed test suite scores it. */
export default function PracticeStage() {
  const bundle = useEnv((s) => s.bundle)!;
  const { scene } = bundle;
  const [view, setView] = useState<View>("cell");
  const [job, setJob] = useState<Job | null>(null);
  const [episodes, setEpisodes] = useState(120);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);

  const active = job !== null && ["queued", "running", "validating"].includes(job.status);
  const items = scene.objects.filter((o) => o.kind === "item");

  useEffect(() => {
    api<{ job: Job | null }>(`/api/scenes/${scene.scene_id}/job`).then((r) => setJob(r.job), () => {});
  }, [scene.scene_id]);

  useEffect(() => {
    if (!active) return;
    const id = job.job_id;
    const poll = () => api<Job>(`/api/jobs/${id}`).then(setJob, (e) => setError(e.message));
    timer.current = setTimeout(poll, 600);
    return () => clearTimeout(timer.current);
  }, [active, job]);

  const start = async () => {
    setError(null);
    try {
      setJob(await api<Job>("/api/jobs", { scene_id: scene.scene_id, episodes }));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const last = job?.progress.at(-1);
  const total = job?.hyperparams.episodes ?? episodes;
  const stale = job?.status === "done" && job.config_hash !== bundle.config_hash;

  return (
    <StageLayout
      view={view}
      setView={setView}
      hint="The cell as it will be practised · go back to Environment to change it"
      aside={
        <>
          <Section title="Run">
            <Row k="Task" v={scene.brief.task.template_id} />
            <Row k="Config" v={<span title={bundle.config_hash}>{bundle.config_hash}</span>} />
            <Row k="Items in cell" v={`${items.length} (${[...new Set(items.map((i) => i.name))].join(", ") || "none"})`} />
          </Section>

          <Section title="Practice runs">
            <div className="flex items-center justify-between text-sm">
              <span className="text-ink/70">Runs</span>
              <div className="flex gap-1">
                {EPISODES.map((n) => (
                  <button key={n} disabled={active} onClick={() => setEpisodes(n)} className={`rounded-[3px] px-2 py-1 font-mono text-[11px] ${episodes === n ? "bg-ink text-white" : "bg-ink/[0.06] text-ink/70 hover:bg-ink/[0.1]"}`}>
                    {n}
                  </button>
                ))}
              </div>
            </div>
            <p className="text-[11px] leading-relaxed text-ink/45">
              Each run is a full MuJoCo episode of this cell with item weights, positions and angles varied, and in half of them items are shoved or knocked off the cup. The runs tune four settings of the robot's motion planner (speed, final approach, clearance, settle time).
            </p>
            <p className="text-[11px] leading-relaxed text-ink/45">
              This runs on the backend's CPU, not a Verda GPU, and it tunes a scripted planner. It is not reinforcement learning and produces no neural network.
            </p>
          </Section>

          <Section title="Score per round" aside={last && <span className="font-mono text-[10px] text-ink/50">{Math.min(last.step, total)} / {total} runs</span>}>
            <div className="relative h-32 overflow-hidden rounded-[3px] bg-white shadow-[0_0_0_1px_rgb(7_9_16/0.06)]">
              <Chart job={job} />
            </div>
            <p className="flex gap-3 font-mono text-[10px] text-ink/50">
              <span><span className="text-accent">━</span> best so far</span>
              <span><span className="text-cool-blue">━</span> round average</span>
              <span>items shelved / min, minus drops</span>
            </p>
            {job?.status === "validating" && (
              <p className="text-[11px] text-ink/60">
                <Spinner /> Running the test suite…
              </p>
            )}
          </Section>

          {job?.status === "failed" && (
            <Section title="Failed">
              <pre className="whitespace-pre-wrap text-[10px] text-accent">{job.error}</pre>
            </Section>
          )}

          {job?.report && (
            <Section title="Simulation test report" aside={<span className={`label text-[10px] ${job.report.overall_pass ? "text-emerald-600" : "text-accent"}`}>{job.report.overall_pass ? "Passed" : "Not passed"}</span>}>
              {job.report.tests
                .filter((t) => t.test_id in TEST_LABELS)
                .map((t) => {
                  const cycle = job.report!.tests.find((x) => x.test_id === `${t.test_id}_cycle_time`);
                  return (
                    <div key={t.test_id} className="rounded-[3px] bg-white p-3 shadow-[0_0_0_1px_rgb(7_9_16/0.06)]">
                      <p className="text-sm">{TEST_LABELS[t.test_id]}</p>
                      <p className="mt-1 font-mono text-[11px] text-ink/60">
                        <span className={t.pass ? "text-ink" : "text-accent"}>{((t.value ?? 0) * 100).toFixed(0)}% of items shelved</span> · needs {(t.threshold! * 100).toFixed(0)}% · {t.episodes} runs
                        {cycle?.value != null && <> · {cycle.value}s per item</>}
                      </p>
                    </div>
                  );
                })}
              <p className="text-[11px] text-ink/45">Planner settings: {Object.entries(job.policy?.params ?? {}).map(([k, v]) => `${k} ${v}`).join(" · ")}</p>
              <p className="text-[11px] text-ink/45">A simulation test report, not a safety certificate.</p>
              {stale && <p className="text-[11px] text-accent">The cell has changed since this run. Practise again to test the current layout.</p>}
            </Section>
          )}
          {error && <p className="p-4 text-[11px] text-accent">{error}</p>}
        </>
      }
      footer={
        <div className="space-y-2">
          <button onClick={start} disabled={active || !items.length} className={primaryButton}>
            {active ? "Practising…" : job?.status === "done" ? "Practise again" : "Start practice runs"} <span>{active ? <Spinner /> : "→"}</span>
          </button>
          {job?.status === "done" && (
            <a href={`/env/${scene.scene_id}/live`} className={`${primaryButton} !bg-accent hover:!bg-ink`}>
              Watch it work, live <span>→</span>
            </a>
          )}
        </div>
      }
    >
      <WarehouseViewport view={view} brief={scene.brief} manifest={bundle.render} />
    </StageLayout>
  );
}
