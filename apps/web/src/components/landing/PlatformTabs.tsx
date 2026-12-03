import { useState, type ReactNode } from "react";

const Terminal = ({ title, children }: { title: string; children: ReactNode }) => (
  <div className="w-full overflow-hidden rounded-[6px] border border-white/10 bg-[#0b0d14]/85 backdrop-blur text-[13px] text-white/85">
    <div className="flex items-center justify-between border-b border-white/10 px-4 py-2 font-mono text-[11px] text-white/45">
      <span>{title}</span>
      <span className="flex gap-1.5">
        <i className="h-2 w-2 rounded-full bg-white/15" />
        <i className="h-2 w-2 rounded-full bg-white/15" />
        <i className="h-2 w-2 rounded-full bg-accent" />
      </span>
    </div>
    <div className="p-4">{children}</div>
  </div>
);

const RewardCurve = () => {
  const pts = Array.from({ length: 60 }, (_, i) => `${((i / 59) * 300).toFixed(1)},${(110 - 95 * (1 - Math.exp(-i / 14)) + Math.sin(i * 1.7) * 4).toFixed(1)}`).join(" ");
  return (
    <svg viewBox="0 0 300 120" className="h-36 w-full">
      {[30, 60, 90].map((y) => (
        <line key={y} x1="0" x2="300" y1={y} y2={y} stroke="rgb(255 255 255 / 0.08)" />
      ))}
      <polyline points={pts} fill="none" stroke="#ff5a1f" strokeWidth="2" />
    </svg>
  );
};

const STEPS = [
  {
    title: "Describe",
    lead: "Plain English in, MJCF out.",
    body: "The model picks a morphology, sizes links and joints, and lays out an environment that matches the task. No XML, no CAD.",
    panel: (
      <Terminal title="prompt → quadruped_01.xml">
        <div className="mb-3 font-mono text-[12px] text-accent">{"> a quadruped that carries 5 kg up warehouse stairs"}</div>
        <pre className="font-mono text-[11.5px] leading-relaxed text-white/70">{`<body name="torso" pos="0 0 0.45">
  <freejoint/>
  <geom type="box" size="0.3 0.15 0.06"/>
  <body name="fl_hip" pos="0.25 0.15 0">
    <joint type="hinge" axis="0 1 0" range="-45 45"/>
    <geom type="capsule" size="0.03 0.1"/>
    …`}</pre>
      </Terminal>
    ),
  },
  {
    title: "Assemble",
    lead: "A scene editor with a copilot attached.",
    body: "Drag robots, props and AI-generated assets into the world, then tweak by chatting. Every change is a typed, validated scene edit.",
    panel: (
      <Terminal title="scene / 3 objects">
        <div className="grid grid-cols-3 gap-2 font-mono text-[11px]">
          {["quadruped", "stairs", "pallet", "ramp", "shelf", "crate"].map((a, i) => (
            <div key={a} className={`rounded border px-2 py-3 text-center ${i === 1 ? "border-accent text-accent" : "border-white/10 text-white/60"}`}>
              {a}
            </div>
          ))}
        </div>
        <div className="mt-3 font-mono text-[11.5px] text-white/60">
          <span className="text-accent">copilot</span> add_prop(stairs, pos=[1.5, 0, 0], fixed=true) ✓
        </div>
      </Terminal>
    ),
  },
  {
    title: "Train",
    lead: "GPUs on demand, results in real time.",
    body: "Submit a PPO job from the dashboard. Credits are charged per GPU-minute and reward curves stream back over a websocket.",
    panel: (
      <Terminal title="job_4f2a · ppo · 1×A100">
        <div className="flex justify-between font-mono text-[11px] text-white/50">
          <span>mean episode reward</span>
          <span className="text-emerald-400">● running 07:42</span>
        </div>
        <RewardCurve />
        <div className="flex justify-between font-mono text-[11px] text-white/40">
          <span>0</span>
          <span>12M steps</span>
        </div>
      </Terminal>
    ),
  },
  {
    title: "Deploy",
    lead: "Same model, same policy, real hardware.",
    body: "Export the MJCF and policy weights with matching observation and action spaces, validated across randomised physics first.",
    panel: (
      <Terminal title="deploy → unit-07">
        {["export mjcf", "export policy (2.1 MB)", "domain randomisation × 512", "push to unit-07"].map((s, i) => (
          <div key={s} className="flex items-center justify-between border-b border-white/5 py-2 font-mono text-[12px] last:border-0">
            <span className="text-white/70">{s}</span>
            <span className={i < 3 ? "text-emerald-400" : "text-accent"}>{i < 3 ? "ok" : "live"}</span>
          </div>
        ))}
      </Terminal>
    ),
  },
];

export default function PlatformTabs() {
  const [active, setActive] = useState(0);
  const step = STEPS[active];
  return (
    <div className="grid gap-4 lg:grid-cols-[380px_1fr]">
      <div className="flex flex-col">
        {STEPS.map((s, i) => (
          <button key={s.title} onClick={() => setActive(i)} className="group border-t border-white/10 py-5 text-left last:border-b">
            <div className="flex items-baseline gap-4">
              <span className={`label text-[10px] ${i === active ? "text-accent" : "text-white/35"}`}>0{i + 1}</span>
              <span className={`text-[26px] font-light tracking-tight transition-colors ${i === active ? "text-white" : "text-white/40 group-hover:text-white/70"}`}>{s.title}</span>
            </div>
            <div className={`grid pl-9 transition-all duration-300 ${i === active ? "mt-2 grid-rows-[1fr] opacity-100" : "grid-rows-[0fr] opacity-0"}`}>
              <p className="overflow-hidden text-sm leading-relaxed text-white/55">
                <span className="text-white/85">{s.lead}</span> {s.body}
              </p>
            </div>
          </button>
        ))}
      </div>
      <div className="thermal-panel relative flex min-h-[460px] items-center justify-center overflow-hidden rounded-[6px] p-8">
        <span className="label absolute left-5 top-5 text-[10px] text-white/40">
          Step 0{active + 1} / {step.title}
        </span>
        <div className="w-full max-w-lg">{step.panel}</div>
      </div>
    </div>
  );
}
