import { useEffect, useRef, useState } from "react";
import { sendChat } from "@/lib/chat";
import { useSim } from "@/lib/scene/store";
import AssetPalette from "./AssetPalette";
import ChatPanel from "./ChatPanel";
import MjcfDialog from "./MjcfDialog";
import Viewport from "./Viewport";

export default function Studio({ simId, initialPrompt }: { simId: string; initialPrompt?: string }) {
  const init = useSim((s) => s.init);
  const loaded = useSim((s) => s.simId === simId);
  const objectCount = useSim((s) => s.objects.length);
  const [showMjcf, setShowMjcf] = useState(false);
  const started = useRef(false);

  useEffect(() => {
    init(simId);
    if (initialPrompt && !started.current && !useSim.getState().messages.length) {
      started.current = true;
      sendChat(initialPrompt);
    }
    if (initialPrompt) history.replaceState(null, "", `/studio/${simId}`);
  }, [simId, initialPrompt, init]);

  if (!loaded) return null;

  return (
    <div className="flex h-screen flex-col">
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-black/10 px-4">
        <div className="flex items-center gap-3">
          <a href="/" className="flex items-center gap-2 text-sm font-semibold">
            <img src="/favicon.svg" alt="" className="h-5 w-5" /> <span className="font-mono tracking-[0.06em]">KONE<span className="text-accent">·</span>AI</span>
          </a>
          <span className="text-neutral-300">/</span>
          <span className="font-mono text-xs text-neutral-500">{simId}</span>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <button onClick={() => setShowMjcf(true)} disabled={!objectCount} className="rounded-lg border border-black/10 px-3 py-1.5 hover:bg-black/5 disabled:opacity-40">
            Export MJCF
          </button>
          <button disabled title="GPU training is coming soon" className="rounded-lg bg-neutral-900 px-3 py-1.5 font-medium text-white opacity-40">
            Train on GPU
          </button>
        </div>
      </header>
      <div className="grid min-h-0 flex-1 grid-cols-[280px_1fr_380px] grid-rows-[minmax(0,1fr)]">
        <AssetPalette />
        <Viewport />
        <ChatPanel />
      </div>
      {showMjcf && <MjcfDialog onClose={() => setShowMjcf(false)} />}
    </div>
  );
}
