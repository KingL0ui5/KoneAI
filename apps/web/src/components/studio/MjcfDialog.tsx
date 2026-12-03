import { useMemo, useState } from "react";
import { toMjcf } from "@/lib/scene/mjcf";
import { useSim } from "@/lib/scene/store";

/** Shows the Studio scene's MJCF, or `xml` when given (e.g. the warehouse packing station). */
export default function MjcfDialog({ onClose, xml: override, fileName }: { onClose: () => void; xml?: string; fileName?: string }) {
  const objects = useSim((s) => s.objects);
  const simId = useSim((s) => s.simId);
  const xml = useMemo(() => override ?? toMjcf(objects), [override, objects]);
  const [copied, setCopied] = useState(false);

  const download = () => {
    const url = URL.createObjectURL(new Blob([xml], { type: "application/xml" }));
    Object.assign(document.createElement("a"), { href: url, download: fileName ?? `kone-${simId}.xml` }).click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-6 backdrop-blur-sm" onClick={onClose}>
      <div className="flex max-h-full w-full max-w-3xl flex-col rounded-2xl border border-black/10 bg-white" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between border-b border-black/10 p-4">
          <div>
            <h2 className="font-medium">MuJoCo MJCF</h2>
            <p className="text-xs text-neutral-500">This is the model that will be submitted for GPU training.</p>
          </div>
          <div className="flex gap-2 text-xs">
            <button
              onClick={async () => {
                await navigator.clipboard.writeText(xml);
                setCopied(true);
                setTimeout(() => setCopied(false), 1500);
              }}
              className="rounded-lg border border-black/10 px-3 py-1.5 hover:bg-black/5"
            >
              {copied ? "Copied" : "Copy"}
            </button>
            <button onClick={download} className="rounded-lg bg-neutral-900 px-3 py-1.5 font-medium text-white hover:bg-neutral-700">
              Download .xml
            </button>
            <button onClick={onClose} className="rounded-lg px-2 text-neutral-500 hover:text-neutral-900">
              ✕
            </button>
          </div>
        </div>
        <pre className="overflow-auto p-4 text-[11px] leading-relaxed text-neutral-700">{xml}</pre>
      </div>
    </div>
  );
}
