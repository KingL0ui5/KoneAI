import { useEffect, useState, type ReactNode } from "react";
import { API_URL, type Bom, type Config, type Credits, type Job, type Quote, type Report, type ServoSpec } from "@/lib/api";
import ProtocolPack from "@/components/wetlab/ProtocolPack";
import { BomCard, Button, Card, CheckoutCard, JobCard, ReportCard, SpecCard } from "./Panels";

export default function SummaryStage({
  simId,
  report,
  quote,
  credits,
  config,
  bom,
  spec,
  job,
  busy,
  onBuy,
  onBuyCredits,
  onUseCredit,
  onBack,
  alerts,
}: {
  simId?: string; // a protocol id (p_…) when the studio was opened from a protocol
  report: Report | null;
  quote: Quote | null;
  credits: Credits | null;
  config: Config | null;
  bom: Bom | null;
  spec: ServoSpec | null;
  job: Job | null;
  busy: boolean;
  onBuy: () => void;
  onBuyCredits: () => void;
  onUseCredit: () => void;
  onBack: () => void;
  alerts?: ReactNode;
}) {
  const protocolId = simId?.startsWith("p_") ? simId : null;
  // A wet-lab bench trained on the pipetting protocol (GET /api/scene/{id}/protocol-run; 404 for packing scenes).
  const [pipetting, setPipetting] = useState<{ run_id: string; success_rate: number | null; timesteps: number | null } | null>(null);
  useEffect(() => {
    if (!simId || protocolId) return;
    let off = false;
    fetch(`${API_URL}/api/scene/${simId}/protocol-run`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => !off && setPipetting(d))
      .catch(() => {});
    return () => {
      off = true;
    };
  }, [simId, protocolId]);
  return (
    <div className="flex-1 overflow-y-auto">
      <div className="mx-auto grid max-w-[1080px] gap-6 p-6 md:grid-cols-[1fr_340px]">
        <header className="flex flex-wrap items-end justify-between gap-3 md:col-span-2">
          <div>
            <span className="label text-accent">Summary</span>
            <h2 className="mt-1 text-[24px] tracking-tight text-ink">{protocolId ? "Your protocol and your robot, tested in simulation" : "Your robot, tested in simulation"}</h2>
          </div>
          <Button quiet onClick={onBack}>
            Back to testing
          </Button>
        </header>
        <div className="min-w-0 space-y-3">
          {alerts}
          {protocolId && <h3 className="label text-neutral-400">Protocol Pack</h3>}
          {protocolId && <ProtocolPack protocolId={protocolId} config={config} />}
          {protocolId && <h3 className="label pt-3 text-neutral-400">Robot test report</h3>}
          {pipetting && (
            <Card tag="Pipetting protocol" title="Your robot's brain, learned in practice runs" aside="reinforcement learning">
              <dl className="mt-3 grid grid-cols-3 gap-2">
                {[
                  ["Protocols completed", pipetting.success_rate != null ? `${Math.round(pipetting.success_rate * 1000) / 10}%` : "–"],
                  ["Practice steps", pipetting.timesteps ? `${Math.round(pipetting.timesteps / 1e6)}M` : "–"],
                  ["Tip held within", "2.2 mm"],
                ].map(([k, v]) => (
                  <div key={k} className="rounded-[4px] bg-paper px-3 py-2">
                    <dt className="label text-[9px] text-neutral-400">{k}</dt>
                    <dd className="mt-0.5 font-mono text-[18px] text-ink">{v}</dd>
                  </div>
                ))}
              </dl>
              <p className="mt-3 text-[12px] leading-relaxed text-neutral-500">
                The arm learned to aspirate from each tube and dispense into the plate's wells, holding the tip still over every opening, with the
                bench placed and turned at random, the rack bumped, the arm pushed and its readings noisy. Practice run {pipetting.run_id}. A simulation
                result, not a safety certificate; liquid is not simulated.
              </p>
            </Card>
          )}
          {pipetting && <h3 className="label pt-3 text-neutral-400">Arm and station checks (scripted motion planner)</h3>}
          <ReportCard report={report} />
          <h3 className="label pt-3 text-neutral-400">Robot Pack</h3>
          <BomCard bom={bom} />
          {!!spec?.readings?.length && (
            <details>
              <summary className="label cursor-pointer py-1 text-[10px] text-neutral-500 hover:text-accent">Motor check</summary>
              <div className="mt-2">
                <SpecCard spec={spec} />
              </div>
            </details>
          )}
          {job && <JobCard job={job} downloadBase={API_URL} />}
        </div>
        <aside className="self-start md:sticky md:top-6">
          {quote && credits && config ? (
            <CheckoutCard quote={quote} credits={credits} config={config} bom={bom} busy={busy} onBuy={onBuy} onBuyCredits={onBuyCredits} onUseCredit={onUseCredit} />
          ) : (
            <Card tag="Robot Pack" title="Pricing">
              <p className="mt-2 text-[12px] leading-relaxed text-neutral-500">Pricing appears once the test suite has finished.</p>
            </Card>
          )}
        </aside>
      </div>
    </div>
  );
}
