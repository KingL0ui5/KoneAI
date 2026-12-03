import { useEffect, useMemo, useRef, useState } from "react";
import { num, wetlab, type Category, type PipettingRun, type Protocol } from "@/lib/wetlab";

const PLAYBACK = 10; // times faster than the simulated clock
const ROLE_FILL: Record<string, string> = { standard: "#0c9c8c", unknown: "#9cc8f5", no_template_control: "#ffffff" };

type Choice = { label: string; value: number; note: string };

/** Products whose figure for `field` was confirmed on the maker's page: only those may feed the simulation. */
function choices(cats: Category[], ids: string[], field: string): Choice[] {
  return cats
    .filter((c) => ids.includes(c.id))
    .flatMap((c) => c.products)
    .filter((p) => p.specs[field]?.evidence === "verified")
    .map((p) => ({ label: p.name, value: p.specs[field].value, note: p.specs[field].condition }));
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
  return (
    <svg viewBox={`${box.x} ${box.y} ${box.w} ${box.h}`} className="w-full rounded-[6px] bg-paper shadow-[inset_0_0_0_1px_var(--color-line)]">
      <rect x={L.plate.corner[0] + ox} y={y(L.plate.corner[1] + oy)} width={L.plate.size[0]} height={L.plate.size[1]} rx="3" fill="#fff" stroke="#dce6e6" />
      {L.plate.wells.map((w) => (
        <circle key={w.name} cx={w.xy[0] + ox} cy={y(w.xy[1] + oy)} r="2.7" fill={ROLE_FILL[w.role]} fillOpacity="0.45" stroke="#0c2126" strokeOpacity="0.25" strokeWidth="0.4" />
      ))}
      {L.tips.map((p, k) => (
        <circle key={k} cx={p[0]} cy={y(p[1])} r="1.6" fill={k < tipsTaken ? "#fff" : "#9cc8f5"} stroke="#0c2126" strokeOpacity="0.2" strokeWidth="0.3" />
      ))}
      {L.tubes.map((tb, k) => (
        <g key={tb.name}>
          <circle cx={tb.xy[0]} cy={y(tb.xy[1])} r="5" fill="#fff" stroke="#0c2126" strokeOpacity="0.4" strokeWidth="0.5" />
          <text x={tb.xy[0]} y={y(tb.xy[1]) - 8 - (k % 2) * 6} textAnchor="middle" fontSize="4.5" fill="#0c2126" fillOpacity="0.6">
            {tb.name.replace(/_/g, " ")}
          </text>
        </g>
      ))}
      {L.strip.map((s) => (
        <circle key={s.name} cx={s.xy[0] + ox} cy={y(s.xy[1] + oy)} r="2.7" fill="#fff" stroke="#0c2126" strokeOpacity="0.4" strokeWidth="0.5" />
      ))}
      <text x={L.strip[0].xy[0] - 6} y={y(L.strip[0].xy[1]) + 2} textAnchor="end" fontSize="5" fill="#0c2126" fillOpacity="0.6">
        dilution strip
      </text>
      <text x={L.tips[0][0] - 2} y={y(L.tips[0][1]) - 6} fontSize="5" fill="#0c2126" fillOpacity="0.6">
        tips
      </text>
      <rect x={L.trash[0] - 12} y={y(L.trash[1]) - 12} width="24" height="24" rx="2" fill="none" stroke="#0c2126" strokeOpacity="0.3" strokeDasharray="2 2" />
      <text x={L.trash[0]} y={y(L.trash[1]) + 20} textAnchor="middle" fontSize="5" fill="#0c2126" fillOpacity="0.6">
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

export default function SimCard({ protocol, cats }: { protocol: Protocol; cats: Category[] }) {
  const pipettes = useMemo(() => choices(cats, ["pipette", "liquid_handler"], "systematic_error_pct"), [cats]);
  const arms = useMemo(() => choices(cats, ["robot_arm"], "repeatability_mm"), [cats]);
  const [offset, setOffset] = useState(0);
  const [pipette, setPipette] = useState(-1);
  const [arm, setArm] = useState(-1);
  const [run, setRun] = useState<PipettingRun | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [t, setT] = useState(0);
  const frame = useRef(0);

  useEffect(() => {
    if (!run) return;
    const start = performance.now();
    const tick = (now: number) => {
      const sim = ((now - start) / 1000) * PLAYBACK;
      setT(Math.min(sim, run.duration_s));
      if (sim < run.duration_s) frame.current = requestAnimationFrame(tick);
    };
    frame.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame.current);
  }, [run]);

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      setRun(
        await wetlab.simulate(protocol.protocol_id, {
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
  const field = "h-9 max-w-[280px] rounded-[3px] bg-paper px-2 text-[13px] shadow-[inset_0_0_0_1px_var(--color-line)]";
  const worst = run ? Math.max(...run.standards.map((s) => Math.abs(s.error_pct)), 1) : 1;

  return (
    <section className="rounded-[6px] bg-white p-5 shadow-[0_0_0_1px_var(--color-line)] md:p-7">
      <div className="label text-[10px] text-accent">Step 4 · MuJoCo runs the dilution series</div>
      <h2 className="mt-1 text-[22px] font-medium tracking-tight">Robot demo</h2>
      <p className="mt-2 max-w-[760px] text-[14px] text-ink/75">
        A three-axis pipetting head runs the {protocol.plan.robot_demo.steps.length} dilution transfers from the plan in MuJoCo, driven by a scripted controller (no learning yet). The physics covers the head's motion; liquid is tracked as numbers. Set what goes wrong on a real bench and see what it does to the standards.
      </p>
      <div className="mt-4 flex flex-wrap items-end gap-4 text-[12px] text-neutral-500">
        <label className="flex flex-col gap-1">
          Rack misplaced by {offset.toFixed(1)} mm
          <input type="range" min="0" max="3" step="0.5" value={offset} onChange={(e) => setOffset(Number(e.target.value))} className="w-[180px] accent-[var(--color-accent)]" />
        </label>
        <label className="flex flex-col gap-1">
          Pipette volume error (from the shortlist)
          <select value={pipette} onChange={(e) => setPipette(Number(e.target.value))} className={field}>
            <option value={-1}>None: every volume exact</option>
            {pipettes.map((p, k) => (
              <option key={p.label} value={k}>
                {p.label}: ±{num(p.value)}%
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          Robot repeatability (from the shortlist)
          <select value={arm} onChange={(e) => setArm(Number(e.target.value))} className={field}>
            <option value={-1}>None: lands exactly</option>
            {arms.map((p, k) => (
              <option key={p.label} value={k}>
                {p.label}: ±{num(p.value)} mm
              </option>
            ))}
          </select>
        </label>
        <button onClick={start} disabled={busy} className="label flex h-10 items-center gap-6 rounded-[3px] bg-ink px-4 text-white transition-colors hover:bg-accent disabled:bg-neutral-300">
          {busy ? "Simulating…" : run ? "Run again" : "Run the simulation"} <span aria-hidden="true">→</span>
        </button>
      </div>
      {pipettes.length + arms.length === 0 && <p className="mt-2 text-[12px] text-neutral-400">Search the hardware above to use a product's confirmed figures here.</p>}
      {error && <p className="mt-3 rounded-[3px] bg-[#f7d4cf] px-3 py-2 text-[13px] text-[#7a1f14]">{error}</p>}
      {run && (
        <div className="mt-5 grid gap-6 lg:grid-cols-[1.25fr_1fr]">
          <div>
            <Deck run={run} t={t} />
            <p className="mt-2 text-[11px] text-neutral-400">
              Top view of the deck, played {PLAYBACK}× faster. Dots: green where the tip was inside the opening, red where it missed. {num(t)} of {num(run.duration_s)} s.
            </p>
          </div>
          <div>
            <dl className="grid grid-cols-3 gap-3 text-[13px]">
              {[
                ["Missed", `${run.metrics.missed} of ${run.metrics.transfer_points}`],
                ["Largest tip error", `${num(run.metrics.max_xy_error_mm)} mm`],
                ["Run time", `${num(run.duration_s)} s`],
              ].map(([k, v]) => (
                <div key={k} className={`rounded-[3px] px-3 py-2 ${k === "Missed" && run.metrics.missed > 0 ? "bg-[#f7d4cf]" : "bg-paper"}`}>
                  <dt className="label text-[9px] text-neutral-400">{k}</dt>
                  <dd className="mt-0.5 font-mono text-[15px]">{v}</dd>
                </div>
              ))}
            </dl>
            <h3 className="label mb-2 mt-5 text-[10px] text-neutral-500">Standards: simulated against intended concentration</h3>
            <table className="w-full text-[13px]">
              <tbody>
                {run.standards.map((s) => (
                  <tr key={s.standard}>
                    <td className="w-10 border-b border-line/60 py-1.5 font-mono">{s.standard}</td>
                    <td className="border-b border-line/60 py-1.5">
                      <div className="h-2 rounded-full bg-paper">
                        <div className={`h-2 rounded-full ${Math.abs(s.error_pct) > 20 ? "bg-[#d6402b]" : "bg-accent"}`} style={{ width: `${Math.min(100, (Math.abs(s.error_pct) / worst) * 100)}%` }} />
                      </div>
                    </td>
                    <td className="w-[120px] border-b border-line/60 py-1.5 text-right font-mono">
                      {s.simulated === 0 ? "empty" : `${s.error_pct > 0 ? "+" : ""}${num(s.error_pct)}%`}
                    </td>
                    <td className="w-[90px] border-b border-line/60 py-1.5 text-right font-mono text-neutral-400">{s.cq_shift_cycles === null ? "–" : `${num(s.cq_shift_cycles)} Cq`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <ul className="mt-3 list-disc space-y-0.5 pl-4 text-[11px] text-neutral-400">
              {run.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}
