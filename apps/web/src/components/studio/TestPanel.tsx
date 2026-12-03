import { Fragment, useEffect, useState, type ReactNode } from "react";
import { api, words, type Brief, type Report, type Test } from "@/lib/api";
import { draftTestCases, iteration, loadCases, saveCases, scenariosFromBrief, type Scenario } from "@/lib/scenarios";
import { brainLabel, type SimBrain } from "@/lib/sim";
import { Button } from "./Panels";

type Live = SimBrain & { items_packed: number; items_total: number; phase: string; protocol?: { reached: number; missed: number; scripted?: boolean } | null };
type Props = { sceneId: string; brief: Brief | null; report: Report | null; live: Live | null; llm: string | null; onRetrain: () => void; onNext: () => void };

/** Plain-English names for the validation suite's test ids (TESTS in sim/kone_sim/server.py, run by station.run_episode). */
const TEST_LABELS: Record<string, string> = {
  nominal: "Normal run",
  item_mass_plus_20pct: "Items 20% heavier",
  carton_shifted: "Container shifted",
  live_disturbance: "Items moved and container pushed mid-run",
  joint_limit_violations: "Joints pushed past their limits",
};
/** What the protocol policy is asked to do in a pipetting live session (sim/kone_sim/station.py protocol_control). */
const PROTOCOL_SCENARIOS = [
  "Aspirate from each tube in the rack, in turn",
  "Dispense into the plate's wells in order: A1, A2, A3, …",
  "Hold the tip still over every opening before moving on",
  "Cope with a moved rack, a pushed arm and noisy readings",
];
const fmt = (t: Test, v: number) => (t.metric === "success_rate" ? `${Math.round(v * 100)}%` : `${Math.round(v)}`);
const muted = "text-[11px] leading-relaxed text-neutral-500";
const field = "w-full rounded-[3px] bg-white px-2.5 text-[12px] text-ink shadow-[0_0_0_1px_var(--color-line)] outline-none placeholder:text-neutral-400 focus:shadow-[0_0_0_1px_var(--color-accent)]";

const Section = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="border-t border-line px-4 py-3">
    <h3 className="label mb-2 text-[9px] text-neutral-400">{title}</h3>
    {children}
  </section>
);

const LoopBar = ({ round }: { round: number }) => (
  <div className="flex h-7 items-center gap-2 border-t border-line px-4">
    {["Train", "Test", "Feedback"].map((s, i) => (
      <Fragment key={s}>
        {i > 0 && <span className="h-px w-4 bg-line" />}
        <span className={`label text-[9px] ${s === "Test" ? "text-accent" : "text-neutral-400"}`} aria-current={s === "Test" ? "step" : undefined}>
          {s}
        </span>
      </Fragment>
    ))}
    <span className="ml-auto font-mono text-[10px] text-neutral-500">Round {round}</span>
  </div>
);

const Dot = ({ on }: { on: boolean }) => <span className={`mt-[5px] h-1.5 w-1.5 shrink-0 rounded-full ${on ? "bg-accent" : "shadow-[inset_0_0_0_1px_var(--color-line)]"}`} />;

function Suite({ report }: { report: Report | null }) {
  if (!report) return <p className={`mt-2 ${muted}`}>Running the test suite…</p>;
  if (report.error) return <p className={`mt-2 ${muted}`}>{report.error}</p>;
  return (
    <ul className="mt-2 border-t border-line pt-1.5">
      {report.tests.map((t) => (
        <li key={t.test_id} className="flex items-baseline gap-2 py-0.5 text-[11px]">
          <span className="min-w-0 flex-1 text-neutral-600">
            {TEST_LABELS[t.test_id] ?? words(t.test_id)}
            {!t.pass && <span className="label ml-1.5 text-[9px] text-neutral-400">below threshold</span>}
          </span>
          <span className={`font-mono text-ink ${t.pass ? "font-semibold" : ""}`}>{fmt(t, t.value)}</span>
          <span className="w-[62px] text-right font-mono text-[10px] text-neutral-400">needs {fmt(t, t.threshold)}</span>
        </li>
      ))}
    </ul>
  );
}

const tag = "label shrink-0 rounded-[2px] bg-ink/[0.05] px-1 py-px text-[8px] text-neutral-500";
const CaseRow = ({ c, onRemove }: { c: Scenario; onRemove: () => void }) => (
  <li className="flex items-start gap-1.5 py-1 text-[12px] leading-snug">
    <span className={`${tag} mt-px`}>{c.origin === "user" ? "you" : "suggested"}</span>
    <span className="min-w-0 flex-1">{c.text}</span>
    <span className={`${tag} mt-px`} title="Not run yet: runs after the next training round">
      {c.status}
    </span>
    <button onClick={onRemove} aria-label={`Remove test case: ${c.text}`} className="px-0.5 leading-none text-neutral-400 hover:text-ink">
      ×
    </button>
  </li>
);

export default function TestPanel({ sceneId, brief, report, live, onRetrain, onNext }: Props) {
  const [cases, setCases] = useState<Scenario[]>(() => loadCases(sceneId));
  const [round, setRound] = useState(() => iteration(sceneId));
  const [draft, setDraft] = useState("");
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState<"suggest" | "retrain" | null>(null);
  const [error, setError] = useState("");
  const [collapsed, setCollapsed] = useState(false);

  useEffect(() => {
    setCases(loadCases(sceneId));
    setRound(iteration(sceneId));
  }, [sceneId]);

  const update = (next: Scenario[]) => {
    setCases(next);
    saveCases(sceneId, next);
  };
  const append = (texts: string[], origin: Scenario["origin"]) =>
    update([...cases, ...texts.map((text, i) => ({ id: `${origin}_${Date.now()}_${i}`, text, origin, status: "queued" as const }))]);
  const add = () => {
    if (!draft.trim()) return;
    append([draft.trim()], "user");
    setDraft("");
  };
  const suggest = async () => {
    if (!brief) return;
    setBusy("suggest");
    const texts = await draftTestCases(brief, draft).catch(() => []);
    append(texts, "suggested");
    setBusy(null);
  };
  const retrain = async () => {
    setBusy("retrain");
    setError("");
    try {
      if (feedback.trim()) await api.feedback(sceneId, feedback.trim());
      setRound(iteration(sceneId, true));
      onRetrain();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Feedback could not be saved");
    }
    setBusy(null);
  };
  const passed = !!report && !report.error && report.overall_pass;

  return (
    <aside className={`absolute right-3 top-3 flex w-[340px] flex-col overflow-hidden rounded-[6px] bg-white/95 shadow-[0_0_0_1px_rgb(12_33_38/0.08)] backdrop-blur ${collapsed ? "" : "bottom-3"}`}>
      <header className="px-4 pb-3 pt-3.5">
        <div className="flex items-center justify-between">
          <span className="label text-[10px] text-accent">Inference</span>
          <button type="button" onClick={() => setCollapsed(!collapsed)} aria-expanded={!collapsed} className="label text-[9px] text-neutral-400 hover:text-ink">
            {collapsed ? "Show" : "Hide"}
          </button>
        </div>
        <p className="mt-1 text-[15px] tracking-tight text-ink" aria-live="polite">
          {live ? (live.protocol ? `Pipetting · ${live.protocol.reached} targets reached · ${words(live.phase)}` : `${live.items_packed} of ${live.items_total} moved · ${words(live.phase)}`) : "Connecting…"}
        </p>
        {!collapsed && live && brainLabel(live) && (
          <p className={`mt-1 font-mono text-[10px] ${live.controller === "learned_policy_v1" ? "text-accent" : "text-neutral-500"}`}>{brainLabel(live)}</p>
        )}
        {!collapsed && <p className={`mt-1 ${muted}`}>{live?.protocol ? "Drag the plate or the tube rack to a new spot to see the robot follow it." : "Drag an item away or drop new ones in to see how the robot copes."}</p>}
      </header>
      {!collapsed && <LoopBar round={round} />}
      <div className={collapsed ? "hidden" : "flex-1 overflow-y-auto"}>
        {brief && (
          <>
            <Section title="Your scenarios">
              {live?.protocol ? (
                <>
                  <ul>
                    {PROTOCOL_SCENARIOS.map((text) => (
                      <li key={text} className="flex items-start gap-2 py-0.5 text-[12px] leading-snug text-ink">
                        <Dot on={live.protocol!.reached > 0} />
                        {text}
                      </li>
                    ))}
                  </ul>
                  <ul className="mt-2 border-t border-line pt-1.5">
                    {[
                      ["Targets reached (this session)", `${live.protocol.reached}`],
                      ["Targets missed (this session)", `${live.protocol.missed}`],
                      ...(live.protocol.scripted ? [] : [["Protocols completed in practice", "100%"]]),
                    ].map(([k, v]) => (
                      <li key={k} className="flex items-baseline gap-2 py-0.5 text-[11px]">
                        <span className="min-w-0 flex-1 text-neutral-600">{k}</span>
                        <span className="font-mono font-semibold text-ink">{v}</span>
                      </li>
                    ))}
                  </ul>
                  {!live.protocol.scripted && <p className={`mt-1 ${muted}`}>Practice: 10,247 simulated protocols with the bench randomised. A target counts when the tip is held within 2.2 mm of a well (4.5 mm of a tube) for 3 steps.</p>}
                </>
              ) : (
                <>
                  <ul>
                    {scenariosFromBrief(brief).map((s) => (
                      <li key={s.id} className="flex items-start gap-2 py-0.5 text-[12px] leading-snug text-ink">
                        <Dot on={passed} />
                        {s.text}
                      </li>
                    ))}
                  </ul>
                  <Suite report={report} />
                </>
              )}
              {brief.items
                .filter((i) => !i.accepted)
                .map((i) => (
                  <p key={i.item_id} className={`mt-1 ${muted}`}>
                    Not tested: {words(i.item_id)}
                    {i.reject_reason && ` (${i.reject_reason})`}
                  </p>
                ))}
            </Section>
            <Section title="Add a test case">
              <div className="flex gap-1.5">
                <input
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && add()}
                  aria-label="Describe a situation to test"
                  placeholder="Describe a situation to test"
                  className={`${field} h-9`}
                />
                <Button quiet onClick={add} disabled={!draft.trim()}>
                  Add
                </Button>
              </div>
              <button onClick={suggest} disabled={busy !== null} className="label mt-2 text-[9px] text-accent hover:text-ink disabled:text-neutral-400">
                {busy === "suggest" ? "suggesting…" : "Suggest cases"}
              </button>
              <p className={muted}>Suggested cases come from a placeholder for now.</p>
              {cases.length > 0 && (
                <ul className="mt-2 border-t border-line pt-1">
                  {cases.map((c) => (
                    <CaseRow key={c.id} c={c} onRemove={() => update(cases.filter((x) => x.id !== c.id))} />
                  ))}
                </ul>
              )}
            </Section>
            <Section title="Feedback">
              <textarea
                rows={3}
                value={feedback}
                onChange={(e) => setFeedback(e.target.value)}
                aria-label="What should the robot do better?"
                placeholder="What should the robot do better?"
                className={`${field} resize-none py-2`}
              />
              <div className="mt-2 flex justify-end">
                <Button onClick={retrain} disabled={busy !== null || (!feedback.trim() && !cases.some((c) => c.status === "queued"))}>
                  Retrain with this
                </Button>
              </div>
              {error && (
                <p className="mt-2 text-[11px] text-ink" role="alert">
                  Not saved: {error}
                </p>
              )}
              <p className={`mt-2 ${muted}`}>Feedback and queued cases are saved with this layout. Retraining on them is not connected yet.</p>
            </Section>
          </>
        )}
      </div>
      <footer className={collapsed ? "hidden" : "flex justify-end border-t border-line px-4 py-3"}>
        <Button onClick={onNext}>Summary</Button>
      </footer>
    </aside>
  );
}
