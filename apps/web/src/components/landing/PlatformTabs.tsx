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
    title: "Environment",
    lead: "Arrange the cell with the cursor.",
    body: "Drag the pallet, shelf and items into place, and look up new pieces with Keenable. The robot stays parked and switched off.",
    panel: (
      <Terminal title="environment / robot parked">
        <div className="grid grid-cols-3 gap-2 font-mono text-[11px]">
          {["robot arm", "pallet", "shelf", "carton", "cable reel", "paper box"].map((a, i) => (
            <div key={a} className={`rounded border px-2 py-3 text-center ${i === 1 ? "border-accent text-accent" : "border-white/10 text-white/60"}`}>
              {a}
            </div>
          ))}
        </div>
        <div className="mt-3 font-mono text-[11.5px] text-white/60">
          <span className="text-accent">keenable</span> cable reel: size and weight found, source linked ✓
        </div>
      </Terminal>
    ),
  },
  {
    title: "Practice",
    lead: "Randomised practice runs, then a test.",
    body: "Practice runs in MuJoCo tune the robot's motion planner. A test suite then scores it, including runs where items are shoved.",
    panel: (
      <Terminal title="practice · mujoco · randomised runs">
        <div className="flex justify-between font-mono text-[11px] text-white/50">
          <span>score per practice run</span>
          <span className="text-emerald-400">● practising</span>
        </div>
        <RewardCurve />
        <div className="flex justify-between font-mono text-[11px] text-white/40">
          <span>first run</span>
          <span>latest run</span>
        </div>
      </Terminal>
    ),
  },
  {
    title: "Live",
    lead: "Watch it work, and get in its way.",
    body: "Drag items away with the cursor, even out of the robot's grip, and it goes after them.",
    panel: (
      <Terminal title="live · pallet to shelf">
        <div className="mb-3 font-mono text-[12px] text-accent">{"> you dragged a carton out of the robot's grip"}</div>
        <pre className="font-mono text-[11.5px] leading-relaxed text-white/70">{`robot   carton lost from vacuum cup
robot   looking for carton
robot   moving to carton
robot   vacuum on, lifting
robot   placing carton on shelf
robot   back to pallet
…`}</pre>
      </Terminal>
    ),
  },
  {
    title: "Robot Pack",
    lead: "What you take away.",
    body: "A test report and a parts list with supplier pages sourced by Keenable. Paid once through Creem, in test mode for now.",
    panel: (
      <Terminal title="robot pack · £49 one-off">
        {["test report", "parts list", "supplier pages via Keenable", "payment via Creem"].map((s, i) => (
          <div key={s} className="flex items-center justify-between border-b border-white/5 py-2 font-mono text-[12px] last:border-0">
            <span className="text-white/70">{s}</span>
            <span className={i < 3 ? "text-emerald-400" : "text-accent"}>{i < 3 ? "ok" : "test mode"}</span>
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
