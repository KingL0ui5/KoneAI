import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, trainingUrls, words, type TrainingInfo, type TrainingRun } from "@/lib/api";
import { Button, Card } from "./Panels";
import TrainingCharts from "./TrainingCharts";

const Note = ({ children }: { children: ReactNode }) => <p className="mt-2 text-[12px] leading-relaxed text-neutral-500">{children}</p>;
const ACTIVE = new Set(["starting", "queued", "running"]);

const STATUS: Record<string, string> = {
  starting: "Preparing the GPU machine",
  queued: "Waiting for a free slot",
  running: "Practising",
  done: "Finished",
  stopped: "Stopped early",
  failed: "Failed",
};

/**
 * Practice stage: start a practice run (RL training on the GPU machine), follow its progress and live training curves.
 * Watching, scoring and keeping the trained brain happen in the Live stage (PolicyPanel).
 */
export default function TrainingPanel({ sceneId, onError, onLive }: { sceneId: string; onError: (message: string) => void; onLive?: () => void }) {
  const [info, setInfo] = useState<TrainingInfo | null>(null);
  const [run, setRun] = useState<TrainingRun | null>(null);
  const [busy, setBusy] = useState(false);

  const guard = useCallback(
    async (work: () => Promise<void>) => {
      setBusy(true);
      try {
        await work();
      } catch (e) {
        onError(e instanceof Error ? e.message : String(e));
      } finally {
        setBusy(false);
      }
    },
    [onError],
  );

  useEffect(() => {
    api.trainingInfo().then(setInfo).catch(() => setInfo(null));
    api.trainings(sceneId).then((runs) => setRun(runs[0] ?? null)).catch(() => undefined);
  }, [sceneId]);

  // Follow the run while it is active (and once more after it ends, to pick up the copied results).
  const active = !!run && (ACTIVE.has(run.status) || ((run.status === "done" || run.status === "stopped") && !run.local_dir));
  useEffect(() => {
    if (!run || !active) return;
    const timer = setInterval(() => {
      api.training(run.run_id).then(setRun).catch(() => undefined);
      if (run.status === "starting") api.trainingInfo().then(setInfo).catch(() => undefined);
    }, 3000);
    return () => clearInterval(timer);
  }, [run?.run_id, run?.status, active]);

  const start = () => guard(async () => setRun(await api.startTraining(sceneId, "arm")));

  const p = run?.progress;
  const pct = p ? Math.min(100, Math.round((100 * p.timesteps) / Math.max(p.total_timesteps, 1))) : 0;
  const trained = !!run && (run.models.best || run.models.final);
  const worker = info?.worker;
  const machine =
    info?.provider === "verda"
      ? worker && worker.status !== "deleted" && worker.instance_type
        ? `Verda ${worker.instance_type}${worker.price_per_hour ? ` · €${worker.price_per_hour.toFixed(2)}/h` : ""}`
        : "Verda GPU (started on demand)"
      : "this computer (development)";

  return (
    <div className="space-y-3">
      <Card tag="Practice" title={run ? `${STATUS[run.status] ?? words(run.status)}` : "Train your robot's brain"} aside={machine}>
        {!run && <Note>Your robot's brain practises the task thousands of times on a GPU machine. Follow the training curves here, then watch and judge the result in Live.</Note>}
        {run?.status === "starting" && (
          <>
            <Note>
              {info?.provider === "verda"
                ? "Starting a GPU machine on Verda and installing the simulator. The first start takes 5–10 minutes; later runs reuse the machine while it is on."
                : "Starting the local worker."}
            </Note>
            {worker?.log?.length ? <pre className="mt-2 max-h-32 overflow-y-auto rounded-[3px] bg-ink/[0.04] p-2 text-[11px] leading-snug text-neutral-600">{worker.log.join("\n")}</pre> : null}
          </>
        )}
        {run && p && (
          <div className="mt-3">
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-ink/[0.08]">
              <div className="h-full bg-accent transition-[width] duration-700" style={{ width: `${pct}%` }} />
            </div>
            <div className="mt-1.5 flex flex-wrap justify-between gap-2 text-[12px] text-neutral-500">
              <span>
                {p.timesteps.toLocaleString()} / {p.total_timesteps.toLocaleString()} practice steps ({pct}%)
              </span>
              <span>{Math.round(p.steps_per_s).toLocaleString()} steps/s</span>
              {p.best_mean_reward !== null && <span>best test score {p.best_mean_reward.toFixed(1)}</span>}
            </div>
          </div>
        )}
        {run?.error && <p className="mt-2 text-[13px] text-accent">{run.error}</p>}
        {run?.status === "failed" && run.log_tail.length > 0 && (
          <pre className="mt-2 max-h-40 overflow-y-auto rounded-[3px] bg-ink/[0.04] p-2 text-[11px] leading-snug text-neutral-600">{run.log_tail.join("\n")}</pre>
        )}
        {run?.worker_note && <Note>{run.worker_note}</Note>}
        <div className="mt-3 flex flex-wrap gap-2">
          {(!run || !ACTIVE.has(run.status)) && (
            <Button onClick={start} disabled={busy}>
              {run ? "Practise again" : "Start practice runs"}
            </Button>
          )}
          {run && ACTIVE.has(run.status) && (
            <Button quiet onClick={() => guard(async () => setRun(await api.stopTraining(run.run_id)))} disabled={busy}>
              Stop early (keeps what it learned)
            </Button>
          )}
          {trained && onLive && (
            <Button quiet onClick={onLive}>
              {run && ACTIVE.has(run.status) ? "Watch the best brain so far, in Live" : "Watch it in Live"}
            </Button>
          )}
        </div>
        <Note>Task: arm reaching a target (training template). The lab task is not built yet.</Note>
      </Card>

      {run && run.status !== "starting" && (
        <Card
          tag="Training curves"
          title="How the practice is going"
          aside={
            <a href={trainingUrls(run.run_id).tensorboard} target="_blank" rel="noopener" className="underline decoration-line underline-offset-2 hover:text-accent">
              Open full TensorBoard
            </a>
          }
        >
          <TrainingCharts run={run} />
        </Card>
      )}
    </div>
  );
}
