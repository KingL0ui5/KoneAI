import { useEffect, useState, type ReactNode } from "react";
import MjcfDialog from "@/components/studio/MjcfDialog";
import { API_URL } from "@/lib/api";
import { useEnv } from "@/lib/warehouse/store";
import EditStage from "./EditStage";
import LiveStage from "./LiveStage";
import PackStage from "./PackStage";
import PracticeStage from "./PracticeStage";
import type { View } from "./WarehouseViewport";

export type Stage = "environment" | "practice" | "live" | "pack";

const STAGES: { id: Stage; label: string; path: string }[] = [
  { id: "environment", label: "Environment", path: "" },
  { id: "practice", label: "Practice", path: "/train" },
  { id: "live", label: "Live", path: "/live" },
  { id: "pack", label: "Robot Pack", path: "/pack" },
];

/** Sidebar + viewport layout shared by the three 3D stages. */
export function StageLayout({ aside, footer, hint, view, setView, children }: { aside: ReactNode; footer?: ReactNode; hint: string; view: View; setView: (v: View) => void; children: ReactNode }) {
  return (
    <div className="grid min-h-0 flex-1 grid-cols-[340px_1fr] grid-rows-[minmax(0,1fr)]">
      <aside className="flex min-h-0 flex-col border-r border-line bg-paper">
        <div className="flex-1 overflow-y-auto">{aside}</div>
        {footer && <div className="border-t border-line p-4">{footer}</div>}
      </aside>
      <div className="relative">
        {children}
        <div className="label absolute left-3 top-3 flex gap-1 rounded-[4px] bg-white/90 p-1 text-[10px] backdrop-blur">
          {(["cell", "warehouse"] as const).map((v) => (
            <button key={v} onClick={() => setView(v)} className={`rounded-[3px] px-2.5 py-1 ${view === v ? "bg-accent text-white" : "text-ink/55 hover:bg-ink/[0.06]"}`}>
              {v}
            </button>
          ))}
        </div>
        <div className="pointer-events-none absolute bottom-3 left-3 text-[11px] text-neutral-500">{hint}</div>
      </div>
    </div>
  );
}

export default function EnvWorkspace({ simId, stage, initialPrompt }: { simId: string; stage: Stage; initialPrompt?: string }) {
  const init = useEnv((s) => s.init);
  const bundle = useEnv((s) => s.bundle);
  const error = useEnv((s) => s.error);
  const clearMessages = useEnv((s) => s.clearMessages);
  const [xml, setXml] = useState<string | null>(null);

  useEffect(() => {
    void init(simId, initialPrompt);
    if (initialPrompt) history.replaceState(null, "", location.pathname);
  }, [simId, initialPrompt, init]);

  const exportMjcf = async () => setXml(await fetch(`${API_URL}/api/scenes/${simId}/mjcf`).then((r) => r.text()));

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
        <button onClick={exportMjcf} disabled={!bundle} className="rounded-[3px] border border-line px-3 py-1.5 text-xs hover:bg-ink/[0.04] disabled:opacity-40">
          Export MJCF
        </button>
      </header>

      {error && (
        <div className="flex items-center justify-between gap-4 border-b border-accent/30 bg-accent/10 px-4 py-2 text-sm text-ink">
          <span>{error}</span>
          <button onClick={clearMessages} className="label text-[10px] text-ink/60 hover:text-ink">
            Dismiss
          </button>
        </div>
      )}

      {!bundle ? (
        <div className="label flex flex-1 items-center justify-center text-[10px] text-ink/40">{error ? "Backend unavailable" : "Reading your prompt…"}</div>
      ) : stage === "environment" ? (
        <EditStage />
      ) : stage === "practice" ? (
        <PracticeStage />
      ) : stage === "live" ? (
        <LiveStage />
      ) : (
        <PackStage />
      )}
      {xml && <MjcfDialog xml={xml} fileName={`kone-${simId}-cell.xml`} onClose={() => setXml(null)} />}
    </div>
  );
}

