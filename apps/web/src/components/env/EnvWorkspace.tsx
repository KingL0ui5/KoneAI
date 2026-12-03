import { useEffect, useMemo, useState } from "react";
import MjcfDialog from "@/components/studio/MjcfDialog";
import { toMjcf } from "@/lib/scene/mjcf";
import { buildStation } from "@/lib/warehouse/station";
import { useEnv } from "@/lib/warehouse/store";
import EnvironmentPanel from "./EnvironmentPanel";
import TrainingPanel from "./TrainingPanel";
import WarehouseViewport, { type View } from "./WarehouseViewport";

export type Stage = "environment" | "training";

const STAGES: { id: Stage; label: string; path: string }[] = [
  { id: "environment", label: "Environment", path: "" },
  { id: "training", label: "Training", path: "/train" },
];

export default function EnvWorkspace({ simId, stage, initialPrompt }: { simId: string; stage: Stage; initialPrompt?: string }) {
  const init = useEnv((s) => s.init);
  const loaded = useEnv((s) => s.simId === simId);
  const brief = useEnv((s) => s.brief);
  const arm = useEnv((s) => s.arm);
  const [view, setView] = useState<View>("station");
  const [showMjcf, setShowMjcf] = useState(false);
  const xml = useMemo(() => toMjcf(buildStation(brief, arm), "kone_packing_station"), [brief, arm]);

  useEffect(() => {
    init(simId, initialPrompt);
    if (initialPrompt) history.replaceState(null, "", location.pathname);
  }, [simId, initialPrompt, init]);

  if (!loaded) return null;

  return (
    <div className="flex h-screen flex-col">
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-line px-4">
        <div className="flex items-center gap-3">
          <a href="/" className="flex items-center gap-2 text-sm font-semibold">
            <img src="/favicon.svg" alt="" className="h-5 w-5" /> <span className="font-mono tracking-[0.06em]">KONE<span className="text-accent">·</span>AI</span>
          </a>
          <span className="text-neutral-300">/</span>
          <span className="font-mono text-xs text-neutral-500">{simId}</span>
        </div>
        <nav className="label flex items-center gap-1 text-[10px]">
          {STAGES.map((s, i) => (
            <a key={s.id} href={`/env/${simId}${s.path}`} className={`flex items-center gap-2 rounded-[3px] px-3 py-1.5 ${s.id === stage ? "bg-ink text-white" : "text-ink/55 hover:bg-ink/[0.06]"}`}>
              <span className="opacity-60">0{i + 1}</span> {s.label}
            </a>
          ))}
        </nav>
        <button onClick={() => setShowMjcf(true)} className="rounded-[3px] border border-line px-3 py-1.5 text-xs hover:bg-ink/[0.04]">
          Export MJCF
        </button>
      </header>

      <div className="grid min-h-0 flex-1 grid-cols-[320px_1fr] grid-rows-[minmax(0,1fr)]">
        <aside className="flex min-h-0 flex-col border-r border-line bg-paper">
          <div className="flex-1 overflow-y-auto">{stage === "environment" ? <EnvironmentPanel /> : <TrainingPanel />}</div>
          {stage === "environment" && (
            <div className="border-t border-line p-4">
              <a href={`/env/${simId}/train`} className="label flex h-10 items-center justify-between rounded-[3px] bg-ink px-4 text-white transition-colors hover:bg-accent">
                Continue to training <span>→</span>
              </a>
            </div>
          )}
        </aside>

        <div className="relative">
          <WarehouseViewport view={view} />
          <div className="label absolute left-3 top-3 flex gap-1 rounded-[4px] bg-white/90 p-1 text-[10px] backdrop-blur">
            {(["station", "warehouse"] as const).map((v) => (
              <button key={v} onClick={() => setView(v)} className={`rounded-[3px] px-2.5 py-1 ${view === v ? "bg-accent text-white" : "text-ink/55 hover:bg-ink/[0.06]"}`}>
                {v}
              </button>
            ))}
          </div>
          <div className="pointer-events-none absolute bottom-3 left-3 text-[11px] text-neutral-500">
            Preview motion, not a trained policy · drag to orbit · scroll to zoom
          </div>
        </div>
      </div>
      {showMjcf && <MjcfDialog xml={xml} fileName={`kone-${simId}-station.xml`} onClose={() => setShowMjcf(false)} />}
    </div>
  );
}
