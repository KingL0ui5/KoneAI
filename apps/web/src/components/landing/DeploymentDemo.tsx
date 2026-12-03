import { ContactShadows, OrbitControls } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import type { Group } from "three";
import { GeomMesh } from "@/components/studio/SceneObjectView";
import { AnimatedBody, box, Static, trotGait, type Pose } from "@/components/three/robot";
import { ROBOT_TEMPLATES } from "@/lib/scene/templates";
import type { Geom, Vec3 } from "@/lib/scene/types";

function Warehouse() {
  const shelves = [-2.6, 2.6].flatMap((y) =>
    [-3, -1, 1, 3].map((x) => (
      <Static
        key={`${x}${y}`}
        color="#5b6b8c"
        position={[x, y, 0]}
        geoms={[
          box([0, 0, 0.9], [0.9, 0.3, 0.02], "#cfd6e4"),
          box([0, 0, 1.6], [0.9, 0.3, 0.02], "#cfd6e4"),
          box([0, 0, 0.2], [0.9, 0.3, 0.02], "#cfd6e4"),
          ...[-0.88, 0.88].flatMap((dx) => [-0.28, 0.28].map((dy) => box([dx, dy, 0.9], [0.02, 0.02, 0.9]))),
          box([-0.4, 0, 1.0], [0.25, 0.2, 0.1], "#c69a6a"),
          box([0.35, 0, 1.73], [0.3, 0.22, 0.13], "#b98a5a"),
          box([0.2, 0, 0.36], [0.35, 0.22, 0.16], "#c69a6a"),
        ]}
      />
    )),
  );
  const lanes = [-1.35, 1.35].map((y) => <Static key={y} color="#f5c400" geoms={[box([0, y, 0.002], [4.2, 0.04, 0.002])]} />);
  return (
    <>
      {shelves}
      {lanes}
      <Static color="#d9b98c" position={[4.6, 0, 0]} geoms={[box([0, 0, 0.07], [0.5, 0.5, 0.07]), box([0, 0, 0.35], [0.4, 0.4, 0.21], "#b98a5a")]} />
    </>
  );
}

function QuadrupedPatrol() {
  const root = useMemo(() => ROBOT_TEMPLATES.quadruped.build(), []);
  const group = useRef<Group>(null);
  const pose = useMemo(() => trotGait(), []);
  useFrame(({ clock }) => {
    const t = clock.elapsedTime * 0.11;
    const x = Math.sin(t) * 3.4;
    const dx = Math.cos(t);
    group.current?.position.set(x, 0, -0.04 + Math.abs(Math.sin(clock.elapsedTime * Math.PI * 3.4)) * 0.015);
    group.current?.rotation.set(0, 0, dx >= 0 ? 0 : Math.PI);
  });
  return (
    <>
      <Warehouse />
      <group ref={group}>
        <AnimatedBody body={root} color="#ff4f2e" pose={pose} />
      </group>
    </>
  );
}

type ArmKey = { t: number; yaw: number; p: number; e: number };

function armTimeline(t: number) {
  const PERIOD = 5;
  const cycle = Math.floor(t / PERIOD);
  const local = t % PERIOD;
  const [src, dst] = cycle % 2 === 0 ? [0, Math.PI / 2] : [Math.PI / 2, 0];
  const keys: ArmKey[] = [
    { t: 0, yaw: Math.PI / 4, p: 0.25, e: 0.7 },
    { t: 0.8, yaw: src, p: 0.7, e: 1.0 },
    { t: 1.3, yaw: src, p: 0.9, e: 1.2 },
    { t: 1.6, yaw: src, p: 0.9, e: 1.2 },
    { t: 2.1, yaw: src, p: 0.6, e: 0.9 },
    { t: 3.0, yaw: dst, p: 0.7, e: 1.0 },
    { t: 3.5, yaw: dst, p: 0.9, e: 1.2 },
    { t: 3.8, yaw: dst, p: 0.9, e: 1.2 },
    { t: 4.3, yaw: dst, p: 0.6, e: 0.9 },
    { t: 5.0, yaw: Math.PI / 4, p: 0.25, e: 0.7 },
  ];
  const i = Math.max(0, keys.findIndex((k) => k.t > local) - 1);
  const [a, b] = [keys[i], keys[i + 1] ?? keys[i]];
  const u = b.t === a.t ? 0 : (local - a.t) / (b.t - a.t);
  const s = u * u * (3 - 2 * u);
  const lerp = (x: number, y: number) => x + (y - x) * s;
  return {
    yaw: lerp(a.yaw, b.yaw),
    p: lerp(a.p, b.p),
    e: lerp(a.e, b.e),
    held: local >= 1.5 && local < 3.7,
    restingAt: local < 1.5 ? src : dst,
  };
}

const PARCEL: Geom = { shape: "box", size: [0.035, 0.035, 0.035] };

function ArmSorting() {
  const root = useMemo(() => ROBOT_TEMPLATES.arm.build(), []);
  const held = useRef<Group>(null);
  const free = useRef<Group>(null);
  const pose: Pose = (name, t) => {
    const s = armTimeline(t);
    return ({ shoulder_yaw: s.yaw, shoulder_pitch: s.p, elbow: s.e, wrist: 0 } as Record<string, number>)[name];
  };
  useFrame(({ clock }) => {
    const s = armTimeline(clock.elapsedTime);
    if (held.current) held.current.visible = s.held;
    if (free.current) {
      free.current.visible = !s.held;
      free.current.position.set(Math.cos(s.restingAt) * 0.64, Math.sin(s.restingAt) * 0.64, 0.257);
    }
  });
  const pedestal = (yaw: number, color: string) => (
    <Static key={yaw} color={color} position={[Math.cos(yaw) * 0.64, Math.sin(yaw) * 0.64, 0]} geoms={[box([0, 0, 0.111], [0.12, 0.12, 0.111])]} />
  );
  return (
    <>
      <Static color="#e4e1d8" geoms={[box([0, 0, 0.01], [1.2, 1.2, 0.01])]} />
      {pedestal(0, "#3b82f6")}
      {pedestal(Math.PI / 2, "#22c55e")}
      <AnimatedBody
        body={root}
        color="#ff6a3d"
        pose={pose}
        extras={{ wrist: <group ref={held} position={[0, 0, 0.08]}><GeomMesh geom={PARCEL} color="#c69a6a" selected={false} /></group> }}
      />
      <group ref={free}>
        <GeomMesh geom={PARCEL} color="#c69a6a" selected={false} />
      </group>
    </>
  );
}

const DEMOS = [
  {
    key: "patrol",
    label: "Concept walk-through",
    robot: "Concept only",
    site: "Virtual warehouse",
    policy: "none · animation only",
    stats: [["Status", "Concept"], ["Hardware", "None"], ["Product", "Not offered"]],
    camera: [6.8, 2.6, 2.2] as Vec3,
    target: [0, 0.35, 0] as Vec3,
    autoRotate: false,
    Scene: QuadrupedPatrol,
  },
  {
    key: "sorting",
    label: "Robot arm",
    robot: "Fixed arm · one cell",
    site: "Virtual warehouse",
    policy: "scripted, tuned in simulation",
    stats: [["Max size", "80 cm"], ["Max weight", "~19 kg"], ["Hardware", "None yet"]],
    camera: [1.6, 1.3, 1.8] as Vec3,
    target: [0.2, 0.3, -0.2] as Vec3,
    autoRotate: true,
    Scene: ArmSorting,
  },
];

function useClock() {
  const [s, setS] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setS((x) => x + 1), 1000);
    return () => clearInterval(id);
  }, []);
  return new Date(s * 1000).toISOString().slice(11, 19);
}

export default function DeploymentDemo() {
  const [active, setActive] = useState(0);
  const demo = DEMOS[active];
  const clock = useClock();

  return (
    <div className="overflow-hidden rounded-[6px] bg-white shadow-[0_0_0_1px_rgb(7_9_16/0.06),0_40px_80px_-40px_rgb(111_141_255/0.45)]">
      <div className="flex flex-wrap items-center gap-1 border-b border-line p-2">
        {DEMOS.map((d, i) => (
          <button
            key={d.key}
            onClick={() => setActive(i)}
            className={`label flex h-9 items-center gap-2 rounded-[3px] px-4 transition ${i === active ? "bg-ink text-white" : "text-ink/60 hover:bg-ink/[0.05] hover:text-ink"}`}
          >
            <span className={i === active ? "text-accent" : "text-ink/30"}>0{i + 1}</span>
            {d.label}
          </button>
        ))}
        <span className="label ml-auto pr-3 text-[10px] text-neutral-400">Drag to orbit</span>
      </div>

      <div className="relative aspect-[16/9] w-full bg-[#ecebe6]">
        <Canvas key={demo.key} shadows camera={{ position: demo.camera, fov: 40 }} dpr={[1, 2]}>
          <color attach="background" args={["#ecebe6"]} />
          <fog attach="fog" args={["#ecebe6", 9, 22]} />
          <hemisphereLight args={["#ffffff", "#cfcac0", 1.2]} />
          <directionalLight position={[4, 7, 3]} intensity={1.8} castShadow shadow-mapSize={[2048, 2048]} shadow-camera-left={-7} shadow-camera-right={7} shadow-camera-top={7} shadow-camera-bottom={-7} />
          <mesh rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
            <planeGeometry args={[60, 60]} />
            <meshStandardMaterial color="#e2e0da" />
          </mesh>
          <group rotation={[-Math.PI / 2, 0, 0]}>
            <demo.Scene />
          </group>
          <ContactShadows position={[0, 0.001, 0]} opacity={0.35} scale={14} blur={2.4} far={2} />
          <OrbitControls target={demo.target} enablePan={false} enableZoom={false} maxPolarAngle={Math.PI / 2 - 0.05} autoRotate={demo.autoRotate} autoRotateSpeed={0.35} />
        </Canvas>

        <div className="pointer-events-none absolute inset-0 p-4 font-mono text-[11px] text-white">
          <div className="flex items-start justify-between">
            <div className="rounded-lg bg-black/55 px-2.5 py-1.5 backdrop-blur">
              <span className="mr-1.5 inline-block h-2 w-2 animate-pulse rounded-full bg-red-500 align-middle" />
              PREVIEW · {demo.robot} · {demo.site}
            </div>
            <div className="rounded-lg bg-black/55 px-2.5 py-1.5 backdrop-blur">{clock}</div>
          </div>
          <div className="absolute bottom-4 left-4 right-4 flex flex-wrap items-end justify-between gap-2">
            <div className="rounded-lg bg-black/55 px-2.5 py-1.5 backdrop-blur">planner: {demo.policy}</div>
            <div className="flex gap-2">
              {demo.stats.map(([k, v]) => (
                <div key={k} className="rounded-lg bg-black/55 px-2.5 py-1.5 text-right backdrop-blur">
                  <div className="text-white/60">{k}</div>
                  <div className="text-[13px]">{v}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
