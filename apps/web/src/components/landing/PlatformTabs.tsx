import { useState, type ReactNode } from "react";

const Terminal = ({ title, children }: { title: string; children: ReactNode }) => (
  <div className="w-full overflow-hidden rounded-[6px] border border-white/10 bg-[#0c2126]/85 backdrop-blur text-[13px] text-white/85">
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
      <polyline points={pts} fill="none" stroke="#6fd6c8" strokeWidth="2" />
    </svg>
  );
};

const STEPS = [
  {
    title: "Bench",
    lead: "Describe the bench in plain words.",
    body: "Say what is on it and what should move where. Sizes and weights of the labware are looked up from real supplier pages, and every value keeps a link to its source.",
    panel: (
      <Terminal title="bench / labware lookup">
        <div className="mb-3 font-mono text-[12px] text-accent">{"> move the 50 mL tubes from the rack to the stand by the 96-well plate"}</div>
        <pre className="font-mono text-[11.5px] leading-relaxed text-white/70">{`labware          size               source
96-well plate    127.8 x 85.5 mm    supplier page [1]
50 mL tube       30 x 115 mm        supplier page [2]
tube rack        looking up ...
weights          from the same pages
…`}</pre>
      </Terminal>
    ),
  },
  {
    title: "Practice",
    lead: "The robot practises on a copy of your bench.",
    body: "The bench is rebuilt as a MuJoCo physics simulation. The arm learns the task there by reinforcement learning: trial and error, with a reward for getting it right.",
    panel: (
      <Terminal title="practice / mujoco / reinforcement learning">
        <div className="flex justify-between font-mono text-[11px] text-white/50">
          <span>reward per attempt (illustrative curve)</span>
          <span className="text-aqua">● practising</span>
        </div>
        <RewardCurve />
        <div className="flex justify-between font-mono text-[11px] text-white/40">
          <span>first attempts</span>
          <span>later attempts</span>
        </div>
      </Terminal>
    ),
  },
  {
    title: "Live",
    lead: "Watch it work, then get in its way.",
    body: "Open the simulated bench in your browser and watch the arm do the task. Drag a tube rack or a plate somewhere else and it adapts to the new position.",
    panel: (
      <Terminal title="live / simulated bench">
        <div className="grid grid-cols-3 gap-2 font-mono text-[11px]">
          {["arm", "tube rack", "96-well plate", "tube stand", "beaker", "petri dish"].map((a, i) => (
            <div key={a} className={`rounded border px-2 py-3 text-center ${i === 1 ? "border-accent text-accent" : "border-white/10 text-white/60"}`}>
              {a}
            </div>
          ))}
        </div>
        <div className="mt-3 font-mono text-[11.5px] text-white/60">
          <span className="text-accent">you</span> dragged tube rack to a new spot; arm is heading there
        </div>
      </Terminal>
    ),
  },
  {
    title: "Robot Pack",
    lead: "Everything you need to decide, in one download.",
    body: "A simulation test report, a parts list with supplier links, and build steps. Meant for light labware on a benchtop; not for hazardous or infectious material, sterile work, or working right next to people.",
    panel: (
      <Terminal title="robot pack / contents">
        {["simulation test report", "parts list with supplier links", "build steps", "robot pack (.zip)"].map((s, i) => (
          <div key={s} className="flex items-center justify-between border-b border-white/5 py-2 font-mono text-[12px] last:border-0">
            <span className="text-white/70">{s}</span>
            <span className={i < 3 ? "text-aqua" : "text-accent"}>{i < 3 ? "included" : "download"}</span>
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
      <div className="lab-panel relative flex min-h-[460px] items-center justify-center overflow-hidden rounded-[6px] p-8">
        <span className="label absolute left-5 top-5 text-[10px] text-white/40">
          Step 0{active + 1} / {step.title}
        </span>
        <div className="w-full max-w-lg">{step.panel}</div>
      </div>
    </div>
  );
}
