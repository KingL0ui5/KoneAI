import { useCallback, useEffect, useState, type ReactNode } from "react";
import { api, trainingUrls, type Evaluation, type TrainingRun } from "@/lib/api";
import { Button, Card } from "./Panels";

const Note = ({ children }: { children: ReactNode }) => <p className="mt-2 text-[12px] leading-relaxed text-neutral-500">{children}</p>;

/**
 * Live stage: the trained brain from the latest practice run of this scene (pick-and-place in the customer's own
 * scene, with the saved layout), acting in simulation. It is rendered on the GPU machine and streamed as MJPEG (an
 * <img>), scored on fresh attempts (successes come from the env's `is_success`), and kept or rejected by the customer.
 */
export default function PolicyPanel({ sceneId, onError, onPractice }: { sceneId: string; onError: (message: string) => void; onPractice: () => void }) {
  const [run, setRun] = useState<TrainingRun | null>(null);
  const [imgFailed, setImgFailed] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [playUrl, setPlayUrl] = useState("");
  const [score, setScore] = useState<Evaluation | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [collapsed, setCollapsed] = useState(false);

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
    api
      .trainings(sceneId)
      .then((runs) => {
        const trained = runs.find((r) => r.models.final || r.models.best) ?? null;
        setRun(trained);
        if (trained) setPlayUrl(trainingUrls(trained.run_id).play());
      })
      .catch(() => undefined)
      .finally(() => setLoaded(true));
  }, [sceneId]);

  if (!loaded) return null;
  const toggle = (
    <button type="button" onClick={() => setCollapsed(!collapsed)} aria-expanded={!collapsed} className="label text-[9px] text-neutral-400 hover:text-ink">
      {collapsed ? "Show" : "Hide"}
    </button>
  );
  if (!run) {
    if (collapsed) return <Card tag="Your robot's brain" title="No trained brain yet" aside={toggle} />;
    return (
      <Card tag="Your robot's brain" title="No trained brain yet" aside={toggle}>
        <Note>Start a practice run in Training first: your robot's brain learns to pick up your items and place them, in your own scene. It appears here once the practice run has its first result.</Note>
        <div className="mt-3">
          <Button quiet onClick={onPractice}>
            Go to Training
          </Button>
        </div>
      </Card>
    );
  }

  const finished = run.status === "done" || run.status === "stopped";
  const evaluate = () => guard(async () => setScore(await api.evaluateTraining(run.run_id, 5)));
  const decide = (accept: boolean) => guard(async () => setRun(await api.decideTraining(run.run_id, accept, note)));

  const title = run.decision ? (run.decision.accept ? "You kept this brain" : "You asked for another try") : "Is it good enough?";
  const aside = (
    <span className="flex items-center gap-3">
      {run.models.final ? "final brain" : "best so far"}
      {toggle}
    </span>
  );
  if (collapsed) return <Card tag="Your robot's brain" title={title} aside={aside} />;

  const proto = run.env_id === "KoneProtocol-v0" || run.preset === "protocol_gpu";
  return (
    <Card tag="Your robot's brain" title={title} aside={aside}>
      {playUrl ? (
        imgFailed ? (
          <p className="mt-3 rounded-[3px] bg-ink/[0.04] px-3 py-6 text-center text-[12px] text-neutral-500">Video preview unavailable right now.</p>
        ) : (
          <img src={playUrl} onError={() => setImgFailed(true)} alt={proto ? "Your robot's brain running the pipetting protocol" : "Your robot's brain picking and placing in your scene"} className="mt-3 w-full rounded-[3px] bg-ink/[0.04]" />
        )
      ) : null}
      <Note>
        {proto ? "Your robot's brain running the pipetting protocol: aspirate from a tube, dispense into a well, again and again" : "Your robot's brain picking up and placing your items in your own scene"}{run.scene_revision ? ` (layout version ${run.scene_revision})` : ""}. Rendered on the GPU machine and streamed as video, so your
        computer does no simulation.
      </Note>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button quiet onClick={() => { setImgFailed(false); setPlayUrl(trainingUrls(run.run_id).play()); }}>
          Restart the video
        </Button>
        <Button quiet onClick={evaluate} disabled={busy}>
          Score it on 5 new attempts
        </Button>
      </div>
      {score && (
        <div className="mt-3">
          {score.success_rate !== null && (
            <div className="text-[28px] leading-none tracking-tight">
              {score.successes ?? Math.round(score.success_rate * score.episodes)} of {score.episodes} {proto ? "protocols completed" : "placed"}
            </div>
          )}
          <div className="mt-1 text-[12px] text-neutral-500">
            average score {score.mean_return.toFixed(1)} ± {score.std_return.toFixed(1)} (closer to 0 is better)
          </div>
        </div>
      )}
      {finished && run.models.final && !run.decision && (
        <>
          <textarea
            value={note}
            onChange={(e) => setNote(e.target.value)}
            rows={2}
            placeholder="Optional: what should be better?"
            className="mt-3 w-full rounded-[3px] border border-line p-2 text-[13px] outline-none focus:border-accent"
          />
          <div className="mt-2 flex flex-wrap gap-2">
            <Button onClick={() => decide(true)} disabled={busy}>
              Keep this brain
            </Button>
            <Button quiet onClick={() => decide(false)} disabled={busy}>
              Not good enough
            </Button>
          </div>
        </>
      )}
      {!finished && <Note>Still practising: this is the best brain so far. You can decide once the practice run has finished.</Note>}
      {run.decision?.note && <Note>Your note: {run.decision.note}</Note>}
    </Card>
  );
}
