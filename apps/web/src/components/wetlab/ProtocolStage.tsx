import type { ReactNode } from "react";
import { Button, Card } from "@/components/studio/Panels";
import { num, type Evidence, type Protocol } from "@/lib/wetlab";

const host = (url: string) => new URL(url).hostname.replace(/^www\./, "");
const ROWS = "ABCDEFGH".split("");

/** ✓ = the number is in the source, word for word. ? = Claude gave it but the quote was not found, so it is not used. */
const Mark = ({ evidence, quote }: { evidence: Evidence; quote?: string }) => {
  const ok = evidence === "verified";
  return (
    <span title={quote ? `“${quote}”` : ok ? "Confirmed in the source" : "Not confirmed in the source"} className={`inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[10px] ${ok ? "bg-mint text-ink" : "bg-neutral-200 text-neutral-500"}`}>
      {ok ? "✓" : "?"}
    </span>
  );
};

function Step({ n, title, children }: { n: number; title: string; children: ReactNode }) {
  return (
    <li className="grid grid-cols-[40px_1fr] gap-x-3 border-t border-line py-5 first:border-t-0 first:pt-1">
      <span className="font-mono text-[22px] leading-none text-accent">{n}</span>
      <div className="min-w-0">
        <h3 className="text-[17px] leading-tight tracking-tight text-ink">{title}</h3>
        <div className="mt-2 text-[14px] leading-relaxed text-ink/75">{children}</div>
      </div>
    </li>
  );
}

function PlateMap({ protocol }: { protocol: Protocol }) {
  const wells = protocol.plan.wells;
  const fill = { standard: "bg-accent", unknown: "bg-sky", no_template_control: "bg-white shadow-[inset_0_0_0_1.5px_var(--color-ink)]" };
  return (
    <div className="mt-3 inline-block rounded-[6px] bg-paper p-3">
      <div className="grid grid-cols-[14px_repeat(12,18px)] gap-[5px]">
        <span />
        {Array.from({ length: 12 }).map((_, c) => (
          <span key={c} className="text-center font-mono text-[9px] text-neutral-400">
            {c + 1}
          </span>
        ))}
        {ROWS.map((r) => [
          <span key={r} className="font-mono text-[9px] leading-[18px] text-neutral-400">
            {r}
          </span>,
          ...Array.from({ length: 12 }).map((_, c) => {
            const w = wells[`${r}${c + 1}`];
            return <span key={`${r}${c}`} title={w ? `${r}${c + 1}: ${w.sample}` : `${r}${c + 1}: empty`} className={`h-[18px] w-[18px] rounded-full ${w ? fill[w.role] : "bg-white/70"}`} />;
          }),
        ])}
      </div>
      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-neutral-500">
        {[
          ["bg-accent", "standards"],
          ["bg-sky", "unknown samples"],
          ["bg-white shadow-[inset_0_0_0_1.5px_var(--color-ink)]", "no-template control"],
        ].map(([c, label]) => (
          <span key={label} className="flex items-center gap-1.5">
            <span className={`h-2.5 w-2.5 rounded-full ${c}`} /> {label}
          </span>
        ))}
      </div>
    </div>
  );
}

export default function ProtocolStage({ protocol, onRun, onBack }: { protocol: Protocol; onRun: () => void; onBack: () => void }) {
  const plan = protocol.plan;
  const d = plan.dilution_series;
  const src = protocol.source;
  const ev = protocol.evidence;
  const parts = protocol.components.filter((c) => c.volume_ul !== null);
  const th = "label py-1.5 text-left text-[9px] font-normal text-neutral-400";
  const td = "border-t border-line py-1.5 pr-3 align-top text-[13px]";
  return (
    <div className="mx-auto w-full max-w-[1080px] flex-1 p-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <span className="label text-accent">Protocol · written from {src.url ? "the page" : src.kind === "uploaded_file" ? "your paper" : "your text"}</span>
          <h2 className="mt-1 text-[26px] leading-tight tracking-tight text-ink">{protocol.title}</h2>
          <p className="mt-1 text-[13px] text-neutral-500">
            {src.url ? (
              <a href={src.url} target="_blank" rel="noopener" className="underline decoration-line underline-offset-2 hover:text-accent">
                {host(src.url)} ↗
              </a>
            ) : (
              src.title
            )}
            {protocol.chemistry && ` · ${protocol.chemistry}`}
          </p>
        </div>
        <div className="flex gap-2">
          <Button quiet onClick={onBack}>
            Another protocol
          </Button>
          <Button onClick={onRun}>Run it on the robot</Button>
        </div>
      </header>

      <div className="mt-6 grid items-start gap-6 md:grid-cols-[1fr_320px]">
        <section className="min-w-0 rounded-[6px] bg-white p-6 shadow-[0_0_0_1px_rgb(12_33_38/0.06)]">
          {protocol.summary && <p className="mb-5 text-[15px] leading-relaxed text-ink/70">{protocol.summary}</p>}
          <ol>
            <Step n={1} title={`Mix the reagents: ${num(plan.reaction.total_volume_ul)} µL per reaction`}>
              {parts.length > 0 ? (
                <table className="w-full max-w-[520px]">
                  <thead>
                    <tr>
                      <th className={th}>Reagent</th>
                      <th className={`${th} text-right`}>Per reaction</th>
                      <th className={th} />
                    </tr>
                  </thead>
                  <tbody>
                    {parts.map((c) => (
                      <tr key={c.name} className={c.evidence === "verified" ? "" : "text-neutral-400"}>
                        <td className={td}>
                          {c.name}
                          {c.final_concentration && <span className="text-neutral-400"> · {c.final_concentration}</span>}
                        </td>
                        <td className={`${td} text-right font-mono`}>{num(c.volume_ul)} µL</td>
                        <td className={`${td} w-6 pr-0`}>
                          <Mark evidence={c.evidence} quote={c.quote} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p>The source gives no reagent volumes.</p>
              )}
              <p className="mt-3">
                Prepare <b className="font-medium text-ink">{num(plan.reaction.master_mix_to_prepare_ul)} µL</b> of master mix without template: enough for {plan.totals.wells} wells plus 10%.
              </p>
            </Step>
            <Step n={2} title={`Make the standard curve: ${d.points} points, ${num(d.dilution_factor)}-fold apart`}>
              Put {num(d.volume_per_point_ul)} µL of undiluted standard in tube D1 and {num(d.diluent_ul)} µL of diluent in D2 to D{d.points}. Move <b className="font-medium text-ink">{num(d.transfer_ul)} µL</b> from each tube to the next, mix five times, and take a new tip every time. Errors here add up from tube to tube, so this is where accuracy matters most.
            </Step>
            <Step n={3} title={`Fill the plate: ${plan.totals.wells} wells`}>
              Pipette <b className="font-medium text-ink">{num(plan.reaction.master_mix_volume_ul)} µL</b> of master mix into each well with one tip, then <b className="font-medium text-ink">{num(plan.reaction.template_volume_ul)} µL</b> of template into each well with a new tip per well.
              <div>
                <PlateMap protocol={protocol} />
              </div>
            </Step>
            <Step n={4} title="Run the qPCR">
              {protocol.cycling.length > 0 ? (
                <table className="w-full max-w-[520px]">
                  <thead>
                    <tr>
                      <th className={th}>Step</th>
                      <th className={`${th} text-right`}>Temperature</th>
                      <th className={`${th} text-right`}>Time</th>
                      <th className={`${th} text-right`}>Cycles</th>
                      <th className={th} />
                    </tr>
                  </thead>
                  <tbody>
                    {protocol.cycling.map((c) => (
                      <tr key={c.name} className={c.evidence === "verified" ? "" : "text-neutral-400"}>
                        <td className={td}>{c.name}</td>
                        <td className={`${td} text-right font-mono`}>{c.temp_c === null ? "–" : `${num(c.temp_c)} °C`}</td>
                        <td className={`${td} text-right font-mono`}>{c.time_s === null ? "–" : `${num(c.time_s)} s`}</td>
                        <td className={`${td} text-right font-mono`}>{c.cycles ?? "–"}</td>
                        <td className={`${td} w-6 pr-0`}>
                          <Mark evidence={c.evidence} quote={c.quote} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <p>The source gives no cycling programme. Use the one that comes with your master mix.</p>
              )}
            </Step>
          </ol>
        </section>

        <aside className="space-y-3 md:sticky md:top-16">
          <Card tag="Checked" title={`${ev.verified} of ${ev.numbers_quoted} numbers confirmed`} aside="Claude + code">
            <p className="mt-2 text-[12px] leading-relaxed text-neutral-500">
              Claude read the source and gave a quote for every number. Code kept a number only if that quote is in the source word for word. Hover a ✓ to see the quote; grey numbers were not confirmed and are not used.
            </p>
            {plan.assumptions.length > 0 && (
              <div className="mt-3 border-t border-line pt-3 text-[12px] leading-relaxed text-neutral-500">
                <p className="text-[13px] text-ink">Where the source says nothing</p>
                <ul className="mt-1 list-disc space-y-0.5 pl-4">
                  {plan.assumptions.map((a) => (
                    <li key={a}>{a}</li>
                  ))}
                </ul>
              </div>
            )}
          </Card>
          <Card tag="Next" title="The robot runs this protocol">
            <p className="mt-2 text-[12px] leading-relaxed text-neutral-500">
              {plan.totals.transfers} transfers, {plan.totals.tips} tips, one 96-well plate. Every step above becomes a move of the pipetting head in the MuJoCo simulation.
            </p>
            <div className="mt-3 flex">
              <Button onClick={onRun}>Run it on the robot</Button>
            </div>
          </Card>
        </aside>
      </div>
    </div>
  );
}
