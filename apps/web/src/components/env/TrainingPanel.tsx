import { useState } from "react";
import { configHash } from "@/lib/warehouse/station";
import { useEnv } from "@/lib/warehouse/store";
import { Section } from "./EnvironmentPanel";

const NUM_ENVS = [256, 1024, 2048, 4096];

/** Stage 2 placeholder: training config and an empty reward chart until the Verda job runner and progress/v1 stream exist. */
export default function TrainingPanel() {
  const { brief, arm } = useEnv();
  const [numEnvs, setNumEnvs] = useState(2048);
  const accepted = brief.items.filter((i) => i.accepted);

  return (
    <>
      <Section title="Run">
        <Row k="Template" v={brief.task.template_id} />
        <Row k="Config" v={configHash(arm, brief.task.template_id)} />
        <Row k="Items" v={accepted.map((i) => i.item_id).join(", ") || "none"} />
      </Section>

      <Section title="Practice runs">
        <div className="flex items-center justify-between text-sm">
          <span className="text-ink/70">Parallel copies</span>
          <select value={numEnvs} onChange={(e) => setNumEnvs(+e.target.value)} className="rounded-[3px] border border-line bg-white px-2 py-1 font-mono text-xs outline-none">
            {NUM_ENVS.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </div>
        <p className="text-[11px] text-ink/45">Fine-tunes the base pick-and-place policy with randomised items, positions and pushes.</p>
      </Section>

      <Section title="Reward">
        <div className="relative h-32 rounded-[3px] bg-white shadow-[0_0_0_1px_rgb(7_9_16/0.06)]">
          <svg viewBox="0 0 200 100" preserveAspectRatio="none" className="absolute inset-0 h-full w-full">
            {[25, 50, 75].map((y) => (
              <line key={y} x1="0" x2="200" y1={y} y2={y} stroke="#07091010" />
            ))}
          </svg>
          <span className="label absolute inset-0 flex items-center justify-center text-[10px] text-ink/40">No training run yet</span>
        </div>
      </Section>

      <div className="p-4">
        <button disabled title="Needs the Verda job runner" className="label flex h-10 w-full items-center justify-between rounded-[3px] bg-ink px-4 text-white disabled:opacity-40">
          Start training <span>→</span>
        </button>
        <p className="mt-2 text-[11px] text-ink/45">Runs on a Verda GPU. Not connected yet.</p>
      </div>
    </>
  );
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex justify-between gap-3 text-sm">
      <span className="text-ink/55">{k}</span>
      <span className="truncate font-mono text-[11px] text-ink/80" title={v}>
        {v}
      </span>
    </div>
  );
}
