import { ARM_PRESETS, payloadKg, type ArmParam } from "@/lib/warehouse/brief";
import { useEnv } from "@/lib/warehouse/store";

const cm = (m: number) => `${+(m * 100).toFixed(1)}`;

export function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="border-b border-line p-4">
      <h3 className="label text-[10px] text-ink/45">{title}</h3>
      <div className="mt-3 space-y-2">{children}</div>
    </section>
  );
}

function NumberField({ label, value, unit, min, max, step, onChange }: { label: string; value: number; unit: string; min: number; max: number; step: number; onChange: (v: number) => void }) {
  return (
    <label className="flex items-center justify-between gap-3 text-sm">
      <span className="text-ink/70">{label}</span>
      <span className="flex items-center gap-1.5">
        <input
          type="number"
          value={value}
          min={min}
          max={max}
          step={step}
          onChange={(e) => {
            const v = e.target.valueAsNumber;
            if (Number.isFinite(v)) onChange(Math.min(max, Math.max(min, v)));
          }}
          className="w-20 rounded-[3px] border border-line bg-white px-2 py-1 text-right font-mono text-xs outline-none focus:border-accent/60"
        />
        <span className="w-6 font-mono text-[11px] text-ink/45">{unit}</span>
      </span>
    </label>
  );
}

const ARM_LABELS: Record<ArmParam, string> = { upper_arm_length: "Upper arm", forearm_length: "Forearm" };

/** Stage 1: refine the warehouse the prompt produced. Edits feed the same brief the agent will later write. */
export default function EnvironmentPanel() {
  const { prompt, brief, arm, updateBrief, setArm } = useEnv();

  return (
    <>
      <Section title="Your prompt">
        <p className="text-sm leading-relaxed text-ink/80">{prompt ? `“${prompt}”` : <span className="text-ink/45">No prompt. Showing a default warehouse.</span>}</p>
      </Section>

      <Section title="Warehouse">
        <NumberField label="Floor area" unit="m²" value={brief.floor_area_m2} min={100} max={20000} step={100} onChange={(v) => updateBrief({ floor_area_m2: v })} />
        <NumberField label="Aisles" unit="" value={brief.aisles} min={1} max={20} step={1} onChange={(v) => updateBrief({ aisles: Math.round(v) })} />
        <p className="text-[11px] text-ink/45">Scenery only. Physics runs at the packing station.</p>
      </Section>

      <Section title="Items">
        {brief.items.map((i) => (
          <div key={i.item_id} className="flex items-start justify-between gap-3 text-sm">
            <div>
              <p className={i.accepted ? "" : "text-ink/40 line-through"}>{i.item_id.replace(/_/g, " ")}</p>
              {i.reject_reason && <p className="text-[11px] text-accent">Left out: {i.reject_reason}</p>}
            </div>
            <p className="shrink-0 text-right font-mono text-[11px] text-ink/55">
              {i.size_m.map(cm).join("×")} cm
              <br />
              {i.mass_kg} kg{i.mass_estimated && <span title="Estimated, not sourced">*</span>}
            </p>
          </div>
        ))}
        <p className="text-[11px] text-ink/45">* estimated mass</p>
      </Section>

      <Section title="Robot">
        {(Object.keys(ARM_PRESETS) as ArmParam[]).map((p) => (
          <div key={p} className="flex items-center justify-between text-sm">
            <span className="text-ink/70">{ARM_LABELS[p]}</span>
            <div className="flex gap-1">
              {ARM_PRESETS[p].map((v) => (
                <button
                  key={v}
                  onClick={() => setArm(p, v)}
                  className={`rounded-[3px] px-2 py-1 font-mono text-[11px] ${arm[p] === v ? "bg-ink text-white" : "bg-ink/[0.06] text-ink/70 hover:bg-ink/[0.1]"}`}
                >
                  {cm(v)}
                </button>
              ))}
            </div>
          </div>
        ))}
        <p className="text-[11px] text-ink/45">
          Link lengths in cm. Same STS3215 servos at every joint. Est. payload {payloadKg(arm)} kg (unverified).
        </p>
      </Section>

      <Section title="Task">
        <p className="text-sm">
          Pick from <b className="font-medium">{brief.task.from}</b> into <b className="font-medium">{brief.task.to.replace(/_/g, " ")}</b>
        </p>
        <ul className="space-y-0.5 text-[11px] text-ink/45">
          {brief.assumptions.map((a) => (
            <li key={a}>· {a}</li>
          ))}
        </ul>
      </Section>
    </>
  );
}
