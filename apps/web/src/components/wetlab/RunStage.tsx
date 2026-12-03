import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Button, Card } from "@/components/studio/Panels";
import { num, wetlab, type Category, type PipettingRun, type Protocol } from "@/lib/wetlab";

const REPLAY_S = 30; // the whole run is replayed in about this many seconds
const PHASES = ["dilution_series", "master_mix", "template"];
const PHASE: Record<string, string> = { dilution_series: "Standard curve", master_mix: "Master mix into the plate", template: "Template into the plate" };
/** The main studio: an arm handling this protocol's labware in the 3D simulation. */
const STUDIO_PROMPT = "We move 96-well plates (12.8×8.5×1.4 cm) and 1.5 mL tube racks (9×6×4 cm) from the bench into a carrier in a 30 m² lab";
const ROLE_FILL: Record<string, string> = { standard: "#0c9c8c", unknown: "#9cc8f5", no_template_control: "#ffffff" };
const host = (url: string) => new URL(url).hostname.replace(/^www\./, "");
const place = (p: { well: string }) => p.well.replace(/_/g, " ");

type Choice = { label: string; value: number };

/** Products whose figure for `field` was confirmed on the maker's page: only those may feed the simulation. */
function choices(cats: Category[], ids: string[], field: string): Choice[] {
  return cats
    .filter((c) => ids.includes(c.id))
    .flatMap((c) => c.products)
    .filter((p) => p.specs[field]?.evidence === "verified")
    .map((p) => ({ label: p.name, value: p.specs[field].value }));
}

function Deck({ run, t }: { run: PipettingRun; t: number }) {
  const L = run.layout;
  const H = L.deck_mm[1];
  const y = (v: number) => H - v;
  // The strip and the plate are drawn where they really are; the head goes to where it was told they are.
  const [ox, oy] = run.params.labware_offset_mm;
  const box = useMemo(() => {
    const pts = [...L.tips, ...L.tubes.map((p) => p.xy), ...L.strip.map((p) => p.xy), L.trash, L.plate.corner, [L.plate.corner[0] + L.plate.size[0], L.plate.corner[1] - L.plate.size[1]]];
    const xs = pts.map((p) => p[0]);
    const ys = pts.map((p) => p[1]);
    const pad = 22;
    return { x: Math.min(...xs) - pad, y: H - Math.max(...ys) - pad, w: Math.max(...xs) - Math.min(...xs) + 2 * pad, h: Math.max(...ys) - Math.min(...ys) + 2 * pad };
  }, [L, H]);
  const i = useMemo(() => {
    let k = 0;
    while (k < run.trajectory.length - 1 && run.trajectory[k + 1][0] <= t) k++;
    return k;
  }, [run, t]);
  const [, hx, hy, hz, hasTip] = run.trajectory[i];
  const trail = run.trajectory.slice(Math.max(0, i - 40), i + 1).map((p) => `${p[1]},${y(p[2])}`).join(" ");
  const done = run.events.filter((e) => e.t <= t);
  const tipsTaken = done.filter((e) => e.kind === "pick_tip").length;
  const spot = (at: string) => {
    const [lab, well] = at.split(":");
    if (lab === "dilution_strip") return L.strip.find((s) => s.name === well)?.xy;
    if (lab === "tube_rack") return L.tubes.find((s) => s.name === well)?.xy;
    return L.plate.wells.find((s) => s.name === well)?.xy;
  };
  const text = { fontSize: 4.5, fill: "#0c2126", fillOpacity: 0.6 };
  return (
    <svg viewBox={`${box.x} ${box.y} ${box.w} ${box.h}`} className="w-full rounded-[6px] bg-paper shadow-[inset_0_0_0_1px_var(--color-line)]">
      <rect x={L.plate.corner[0] + ox} y={y(L.plate.corner[1] + oy)} width={L.plate.size[0]} height={L.plate.size[1]} rx="3" fill="#fff" stroke="#dce6e6" />
      {L.plate.wells.map((w) => (
        <circle key={w.name} cx={w.xy[0] + ox} cy={y(w.xy[1] + oy)} r="2.7" fill={ROLE_FILL[w.role]} fillOpacity="0.45" stroke="#0c2126" strokeOpacity="0.25" strokeWidth="0.4" />
      ))}
      <text x={L.plate.corner[0] + ox} y={y(L.plate.corner[1] + oy) - 4} {...text}>
        96-well plate
      </text>
      {L.tips.map((p, k) => (
        <circle key={k} cx={p[0]} cy={y(p[1])} r="1.6" fill={k < tipsTaken ? "#fff" : "#9cc8f5"} stroke="#0c2126" strokeOpacity="0.2" strokeWidth="0.3" />
      ))}
      {L.tubes.map((tb, k) => (
        <g key={tb.name}>
          <circle cx={tb.xy[0]} cy={y(tb.xy[1])} r="5" fill="#fff" stroke="#0c2126" strokeOpacity="0.4" strokeWidth="0.5" />
          <text x={tb.xy[0]} y={y(tb.xy[1]) - 8 - (k % 2) * 6} textAnchor="middle" {...text}>
            {tb.name.replace(/_/g, " ")}
          </text>
        </g>
      ))}
      {L.strip.map((s) => (
        <circle key={s.name} cx={s.xy[0] + ox} cy={y(s.xy[1] + oy)} r="2.7" fill="#fff" stroke="#0c2126" strokeOpacity="0.4" strokeWidth="0.5" />
      ))}
      <text x={L.strip[0].xy[0] - 6} y={y(L.strip[0].xy[1]) + 2} textAnchor="end" {...text}>
        dilution strip
      </text>
      <text x={L.tips[0][0] - 2} y={y(L.tips[0][1]) - 6} {...text}>
        tips
      </text>
      <rect x={L.trash[0] - 12} y={y(L.trash[1]) - 12} width="24" height="24" rx="2" fill="none" stroke="#0c2126" strokeOpacity="0.3" strokeDasharray="2 2" />
      <text x={L.trash[0]} y={y(L.trash[1]) + 20} textAnchor="middle" {...text}>
        trash
      </text>
      {done
        .filter((e) => e.kind === "aspirate" || e.kind === "dispense")
        .map((e, k) => {
          const p = spot(e.at);
          return p ? <circle key={k} cx={p[0]} cy={y(p[1])} r="1.5" fill={e.ok ? "#0c9c8c" : "#d6402b"} /> : null;
        })}
      <polyline points={trail} fill="none" stroke="#0c9c8c" strokeOpacity="0.5" strokeWidth="0.8" />
      <circle cx={hx} cy={y(hy)} r={hz < 20 ? 3.2 : 5} fill={hasTip ? "#0c2126" : "none"} fillOpacity="0.85" stroke="#0c2126" strokeWidth="1" />
    </svg>
  );
}

const Mark = ({ ok, title }: { ok: boolean; title?: string }) => (
  <span title={title} className={`inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[10px] ${ok ? "bg-mint text-ink" : "bg-neutral-200 text-neutral-500"}`}>
    {ok ? "✓" : "?"}
  </span>
);

function Stage({ state, title, children }: { state: "done" | "active" | "todo" | "warn"; title: string; children: ReactNode }) {
  const dot = { done: "bg-accent", active: "animate-pulse bg-accent", warn: "bg-[#d6402b]", todo: "bg-neutral-300" }[state];
  return (
    <li className="flex gap-3">
      <span className={`mt-[5px] h-2.5 w-2.5 shrink-0 rounded-full ${dot}`} />
      <div className="min-w-0">
        <div className={`text-[13px] ${state === "todo" ? "text-neutral-400" : "text-ink"}`}>{title}</div>
        <div className="text-[12px] leading-snug text-neutral-500">{children}</div>
      </div>
    </li>
  );
}

export default function RunStage({ protocol, cats, onNext }: { protocol: Protocol; cats: Category[]; onNext: () => void }) {
  const plan = protocol.plan;
  const steps = plan.steps;
  const [view, setView] = useState<"pipetting" | "arm">("pipetting");
  const [armOpened, setArmOpened] = useState(false); // once opened the studio stays loaded, so switching views does not restart it
  const studio = `/studio/${protocol.protocol_id.replace(/[^A-Za-z0-9_-]/g, "").slice(0, 30)}?prompt=${encodeURIComponent(STUDIO_PROMPT)}`;
  const pipettes = useMemo(() => choices(cats, ["pipette", "liquid_handler"], "systematic_error_pct"), [cats]);
  const arms = useMemo(() => choices(cats, ["robot_arm"], "repeatability_mm"), [cats]);
  const [offset, setOffset] = useState(0);
  const [pipette, setPipette] = useState(-1);
  const [arm, setArm] = useState(-1);
  const [run, setRun] = useState<PipettingRun | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [t, setT] = useState(0);
  const [play, setPlay] = useState(0);
  const frame = useRef(0);
  const list = useRef<HTMLDivElement>(null);

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      setRun(
        await wetlab.simulate(protocol.protocol_id, {
          phases: PHASES,
          labware_offset_mm: [offset, 0],
          systematic_pct: pipette >= 0 ? pipettes[pipette].value : 0,
          repeatability_mm: arm >= 0 ? arms[arm].value : 0,
        }),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  // The robot starts on its own when the screen opens.
  useEffect(() => {
    start();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [protocol.protocol_id]);

  useEffect(() => {
    if (!run) return;
    const began = performance.now();
    const speed = Math.max(10, run.duration_s / REPLAY_S);
    const tick = (now: number) => {
      const sim = ((now - began) / 1000) * speed;
      setT(Math.min(sim, run.duration_s));
      if (sim < run.duration_s) frame.current = requestAnimationFrame(tick);
    };
    frame.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame.current);
  }, [run, play]);

  const transfers = useMemo(() => (run ? run.events.filter((e) => e.kind === "aspirate" || e.kind === "dispense") : []), [run]);
  const finished = !!run && t >= run.duration_s;
  const activeN = run && !finished ? (steps.find((s) => transfers.some((e) => e.step === s.n && e.t > t))?.n ?? null) : null;
  const status = (n: number): "todo" | "active" | "done" | "missed" => {
    const evs = transfers.filter((e) => e.step === n);
    const past = evs.filter((e) => e.t <= t);
    if (evs.length && past.length === evs.length) return past.every((e) => e.ok) ? "done" : "missed";
    return n === activeN ? "active" : "todo";
  };
  const doneCount = steps.filter((s) => ["done", "missed"].includes(status(s.n))).length;
  const active = steps.find((s) => s.n === activeN);
  useEffect(() => {
    const el = list.current?.querySelector<HTMLElement>(`[data-n="${activeN}"]`);
    if (el && list.current) list.current.scrollTop = el.offsetTop - 70;
  }, [activeN]);

  const src = protocol.source;
  const ev = protocol.evidence;
  const d = plan.dilution_series;
  const last = run?.standards[run.standards.length - 1];
  const worst = run ? Math.max(...run.standards.map((s) => Math.abs(s.error_pct)), 1) : 1;
  const field = "h-8 max-w-[220px] rounded-[3px] bg-paper px-2 text-[12px] shadow-[inset_0_0_0_1px_var(--color-line)]";
  const facts: [string, string][] = [
    ["Reaction", `${num(plan.reaction.total_volume_ul)} µL`],
    ["Template", `${num(plan.reaction.template_volume_ul)} µL`],
    ["Standard curve", `${d.points} points, ${num(d.dilution_factor)}-fold`],
    ["On the plate", `${plan.totals.wells} wells`],
  ];

  return (
    <div className="mx-auto grid w-full max-w-[1400px] flex-1 items-start gap-4 p-4 md:grid-cols-[minmax(0,1fr)_300px] xl:grid-cols-[minmax(0,1fr)_380px]">
      <section className="min-w-0 rounded-[6px] bg-white p-4 shadow-[0_0_0_1px_rgb(12_33_38/0.06)] md:p-5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <span className="label text-[10px] text-accent">Robot run · MuJoCo</span>
            <h2 className="mt-1 text-[22px] tracking-tight text-ink">Your protocol on a virtual bench</h2>
          </div>
          <div className="flex gap-1">
            {(
              [
                ["pipetting", "Pipetting"],
                ["arm", "3D arm studio"],
              ] as const
            ).map(([id, label]) => (
              <button key={id} onClick={() => { setView(id); if (id === "arm") setArmOpened(true); }} className={`label h-8 rounded-[3px] px-3 text-[10px] transition-colors ${view === id ? "bg-ink text-white" : "bg-ink/[0.06] text-ink hover:bg-ink hover:text-white"}`}>
                {label}
              </button>
            ))}
          </div>
        </div>
        {armOpened && (
          <div className={view === "arm" ? "mt-3" : "hidden"}>
            <div className="relative h-[640px] overflow-hidden rounded-[6px] bg-paper shadow-[inset_0_0_0_1px_var(--color-line)]">
              <p className="absolute inset-0 flex items-center justify-center gap-3 text-[13px] text-neutral-500">
                <span className="h-2 w-2 animate-pulse rounded-full bg-accent" /> Opening the 3D studio. Claude reads the labware and the sim server builds the bench: about ten seconds.
              </p>
              <iframe src={studio} title="3D arm studio" className="relative h-full w-full" />
            </div>
            <p className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] leading-relaxed text-neutral-400">
              <span>The main 3D simulation: a robot arm moves this protocol's plate and tube rack on the bench. It needs the sim server running.</span>
              <a href={studio} target="_blank" rel="noopener" className="label text-[10px] text-accent hover:underline">
                Open full screen ↗
              </a>
            </p>
          </div>
        )}
        <div className={view === "pipetting" ? "" : "hidden"}>
        <p className="label mt-2 text-[10px] text-neutral-400">{run ? `${num(Math.round(t))} / ${num(Math.round(run.duration_s))} s simulated · replayed in about ${REPLAY_S} s` : busy ? "starting the simulation…" : ""}</p>
        <div className="mt-2">
          {run ? <Deck run={run} t={t} /> : <div className="flex aspect-[16/10] items-center justify-center rounded-[6px] bg-paper text-[13px] text-neutral-400">{error ?? "Starting the simulation…"}</div>}
        </div>
        <div className="mt-3 flex flex-wrap items-end gap-x-5 gap-y-3 text-[11px] text-neutral-500">
          <label className="flex flex-col gap-1">
            Rack misplaced by {offset.toFixed(1)} mm
            <input type="range" min="0" max="3" step="0.5" value={offset} onChange={(e) => setOffset(Number(e.target.value))} className="w-[170px] accent-[var(--color-accent)]" />
          </label>
          {pipettes.length > 0 && (
            <label className="flex flex-col gap-1">
              Pipette volume error
              <select value={pipette} onChange={(e) => setPipette(Number(e.target.value))} className={field}>
                <option value={-1}>None</option>
                {pipettes.map((p, k) => (
                  <option key={p.label} value={k}>
                    {p.label}: ±{num(p.value)}%
                  </option>
                ))}
              </select>
            </label>
          )}
          {arms.length > 0 && (
            <label className="flex flex-col gap-1">
              Robot repeatability
              <select value={arm} onChange={(e) => setArm(Number(e.target.value))} className={field}>
                <option value={-1}>None</option>
                {arms.map((p, k) => (
                  <option key={p.label} value={k}>
                    {p.label}: ±{num(p.value)} mm
                  </option>
                ))}
              </select>
            </label>
          )}
          <div className="ml-auto flex gap-2">
            <Button quiet onClick={() => setPlay((k) => k + 1)} disabled={!run || busy}>
              Replay
            </Button>
            <Button onClick={start} disabled={busy}>
              {busy ? "Simulating…" : "Run again"}
            </Button>
          </div>
        </div>
        {error && run && <p className="mt-3 rounded-[3px] bg-[#f7d4cf] px-3 py-2 text-[13px] text-[#7a1f14]">{error}</p>}
        {run && (
          <div className="mt-4 grid gap-4 border-t border-line pt-4 md:grid-cols-[200px_1fr]">
            <dl className="grid grid-cols-3 gap-2 md:grid-cols-1">
              {[
                ["Missed", `${run.metrics.missed} of ${run.metrics.transfer_points}`],
                ["Largest tip error", `${num(run.metrics.max_xy_error_mm)} mm`],
                ["Last standard", last ? (last.simulated === 0 ? "empty" : `${last.error_pct > 0 ? "+" : ""}${num(last.error_pct)}%`) : "–"],
              ].map(([k, v]) => (
                <div key={k} className={`rounded-[4px] px-3 py-2 ${k === "Missed" && run.metrics.missed > 0 ? "bg-[#f7d4cf]" : "bg-paper"}`}>
                  <dt className="label text-[9px] text-neutral-400">{k}</dt>
                  <dd className="mt-0.5 font-mono text-[16px]">{v}</dd>
                </div>
              ))}
            </dl>
            <div>
              <h3 className="label mb-1.5 text-[9px] text-neutral-400">Each standard: simulated against intended concentration</h3>
              {run.standards.map((s) => (
                <div key={s.standard} className="flex items-center gap-3 py-[3px] text-[12px]">
                  <span className="w-7 font-mono">{s.standard}</span>
                  <div className="h-1.5 flex-1 rounded-full bg-paper">
                    <div className={`h-1.5 rounded-full ${Math.abs(s.error_pct) > 20 ? "bg-[#d6402b]" : "bg-accent"}`} style={{ width: `${Math.min(100, (Math.abs(s.error_pct) / worst) * 100)}%` }} />
                  </div>
                  <span className="w-[72px] text-right font-mono">{s.simulated === 0 ? "empty" : `${s.error_pct > 0 ? "+" : ""}${num(s.error_pct)}%`}</span>
                </div>
              ))}
            </div>
          </div>
        )}
        </div>
        <p className="mt-3 text-[11px] leading-relaxed text-neutral-400">
          A pipetting head with a scripted controller, no learning yet. MuJoCo simulates the head's motion; liquid is tracked as numbers. Volume errors are a model, not a measurement.
        </p>
      </section>

      <aside className="space-y-3 md:sticky md:top-16">
        <Card tag="Pipeline" title="From the source to the bench" aside={finished ? "done" : run ? "live" : "starting"}>
          <ol className="mt-3 space-y-2.5">
            <Stage state="done" title="Found">
              {src.url ? `${src.read_by ?? "Keenable"} read ${host(src.url)}` : src.kind === "uploaded_file" ? "Your paper, read in your browser" : "Pasted by you"}
            </Stage>
            <Stage state="done" title="Read">
              Claude recorded {ev.numbers_quoted} numbers, each with a quote
            </Stage>
            <Stage state={ev.verified < ev.numbers_quoted ? "warn" : "done"} title="Checked">
              Code found {ev.verified} of {ev.numbers_quoted} word for word in the source
              {ev.verified < ev.numbers_quoted && "; the rest are left out of the plan"}
            </Stage>
            <Stage state="done" title="Planned">
              {plan.totals.transfers} transfers, {plan.totals.tips} tips, one 96-well plate
            </Stage>
            <Stage state={finished ? "done" : run ? "active" : "todo"} title="Robot run">
              {!run ? "Starting…" : finished ? `${steps.length} transfers done` : active ? `Transfer ${doneCount + 1} of ${steps.length}: ${num(active.volume_ul)} µL ${place(active.from)} → ${place(active.to)}` : "Moving…"}
            </Stage>
            <Stage state={!finished ? "todo" : run!.metrics.missed > 0 ? "warn" : "done"} title="Result">
              {finished ? `${run!.metrics.missed} missed · last standard ${last && last.simulated > 0 ? `${last.error_pct > 0 ? "+" : ""}${num(last.error_pct)}%` : "empty"}` : "After the run"}
            </Stage>
          </ol>
          <div ref={list} className="relative mt-3 max-h-[260px] overflow-y-auto rounded-[4px] bg-paper p-1.5">
            {steps.map((s, k) => {
              const st = status(s.n);
              return (
                <div key={s.n}>
                  {(k === 0 || steps[k - 1].phase !== s.phase) && <div className="label px-2 pb-1 pt-2 text-[9px] text-neutral-400">{PHASE[s.phase] ?? s.phase}</div>}
                <div data-n={s.n} className={`flex items-center gap-2 rounded-[3px] px-2 py-1 font-mono text-[11px] ${st === "active" ? "bg-white shadow-[0_0_0_1px_var(--color-accent)]" : ""} ${st === "todo" ? "text-neutral-400" : "text-ink"}`}>
                  <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${st === "done" ? "bg-accent" : st === "missed" ? "bg-[#d6402b]" : st === "active" ? "animate-pulse bg-accent" : "bg-neutral-300"}`} />
                  <span className="w-[52px] shrink-0 text-right">{num(s.volume_ul)} µL</span>
                  <span className="min-w-0 flex-1 truncate">
                    {place(s.from)} → {place(s.to)}
                    {s.mix_after ? " · mix" : ""}
                  </span>
                  <span className="shrink-0 text-[10px] text-neutral-400">{st === "missed" ? "missed" : st === "active" ? "now" : st === "done" ? "✓" : ""}</span>
                </div>
                </div>
              );
            })}
          </div>
        </Card>

        <Card tag="Protocol" title={protocol.title} aside={protocol.chemistry}>
          <p className="mt-1 truncate text-[12px] text-neutral-500">
            {src.url ? (
              <a href={src.url} target="_blank" rel="noopener" className="underline decoration-line underline-offset-2 hover:text-accent">
                {host(src.url)} ↗
              </a>
            ) : src.kind === "uploaded_file" ? (
              `Your paper: ${src.title}`
            ) : (
              "Text you pasted"
            )}
          </p>
          <dl className="mt-3 grid grid-cols-2 gap-2">
            {facts.map(([k, v]) => (
              <div key={k} className="rounded-[4px] bg-paper px-3 py-2">
                <dt className="label text-[9px] text-neutral-400">{k}</dt>
                <dd className="mt-0.5 text-[14px]">{v}</dd>
              </div>
            ))}
          </dl>
          <details className="mt-3">
            <summary className="label cursor-pointer text-[10px] text-neutral-500 hover:text-accent">Every number and its quote</summary>
            <ul className="mt-2 space-y-2 text-[12px]">
              {protocol.components.filter((c) => c.volume_ul !== null).map((c) => (
                <li key={c.name} className={c.evidence === "verified" ? "" : "text-neutral-400"}>
                  <span className="flex items-center justify-between gap-2">
                    <span className="truncate">{c.name}</span>
                    <span className="flex items-center gap-1.5 font-mono">
                      {num(c.volume_ul)} µL <Mark ok={c.evidence === "verified"} />
                    </span>
                  </span>
                  {c.quote && <span className="mt-0.5 line-clamp-2 block italic text-neutral-400">“{c.quote}”</span>}
                </li>
              ))}
              {protocol.cycling.map((c) => (
                <li key={c.name} className={c.evidence === "verified" ? "" : "text-neutral-400"}>
                  <span className="flex items-center justify-between gap-2">
                    <span className="truncate">{c.name}</span>
                    <span className="flex items-center gap-1.5 font-mono">
                      {num(c.temp_c)} °C{c.time_s !== null && ` · ${num(c.time_s)} s`}
                      {c.cycles ? ` ×${c.cycles}` : ""} <Mark ok={c.evidence === "verified"} />
                    </span>
                  </span>
                  {c.quote && <span className="mt-0.5 line-clamp-2 block italic text-neutral-400">“{c.quote}”</span>}
                </li>
              ))}
            </ul>
            {plan.assumptions.length > 0 && (
              <div className="mt-3 text-[12px] text-neutral-500">
                Where the source says nothing, the plan uses:
                <ul className="mt-1 list-disc space-y-0.5 pl-4">
                  {plan.assumptions.map((a) => (
                    <li key={a}>{a}</li>
                  ))}
                </ul>
              </div>
            )}
          </details>
        </Card>

        <div className="flex justify-end">
          <Button onClick={onNext}>Choose the hardware</Button>
        </div>
      </aside>
    </div>
  );
}
