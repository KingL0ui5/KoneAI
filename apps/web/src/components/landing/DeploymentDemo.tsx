import { ContactShadows, OrbitControls } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import { DoubleSide, type Group } from "three";
import { ALONG_Z, GeomMesh } from "@/components/studio/SceneObjectView";
import { AnimatedBody, box, Static, type Pose } from "@/components/three/robot";
import { ROBOT_TEMPLATES } from "@/lib/scene/templates";
import type { Body, Geom, Vec3 } from "@/lib/scene/types";

const TEAL = "#0c9c8c";
const STEEL = "#b8c4c8";
const BENCH_TOP = 0.02;
const REACH = 0.297;
const TUBE_Z = 0.0875;

const cyl = (pos: Vec3, r: number, half: number, color?: string): Geom => ({ shape: "cylinder", pos, size: [r, half], color });

function Glass({ position, r, half, color, opacity, open = false }: { position: Vec3; r: number; half: number; color: string; opacity: number; open?: boolean }) {
  return (
    <mesh position={position} rotation={ALONG_Z}>
      <cylinderGeometry args={[r, r, half * 2, 32, 1, open]} />
      <meshStandardMaterial color={color} transparent opacity={opacity} roughness={0.2} side={open ? DoubleSide : undefined} depthWrite={false} />
    </mesh>
  );
}

function Tube({ liquid = "#9cc8f5" }: { liquid?: string }) {
  return (
    <>
      <Glass position={[0, 0, -0.0075]} r={0.015} half={0.05} color="#9cc8f5" opacity={0.45} />
      <Glass position={[0, 0, -0.0225]} r={0.012} half={0.033} color={liquid} opacity={0.8} />
      <GeomMesh geom={cyl([0, 0, 0.05], 0.017, 0.0075)} color={TEAL} selected={false} />
    </>
  );
}

function Bench() {
  const legs = [-0.52, 0.58].flatMap((x) => [-0.35, 0.55].map((y) => box([x, y, -0.41], [0.02, 0.02, 0.39])));
  return (
    <>
      <Static color="#ffffff" geoms={[box([0.03, 0.1, 0.005], [0.6, 0.5, 0.015])]} />
      <Static color={STEEL} geoms={[box([0.03, 0.1, -0.015], [0.61, 0.51, 0.005]), ...legs]} />
    </>
  );
}

const RACK_SLOTS = [0.257, REACH].flatMap((x) => [-0.045, 0, 0.045].map((y) => [x, y] as const));

function TubeRack() {
  return (
    <>
      <Static
        color="#c9d6d8"
        geoms={[
          box([0.277, 0, 0.024], [0.045, 0.07, 0.004]),
          box([0.277, 0, 0.051], [0.045, 0.07, 0.004]),
          ...[0.236, 0.318].flatMap((x) => [-0.066, 0.066].map((y) => box([x, y, 0.0375], [0.004, 0.004, 0.0095]))),
          ...RACK_SLOTS.map(([x, y]) => cyl([x, y, 0.0553], 0.0165, 0.0004, "#0c2126")),
        ]}
      />
      {RACK_SLOTS.filter(([, y]) => y !== 0).map(([x, y]) => (
        <group key={`${x}${y}`} position={[x, y, TUBE_Z]}>
          <Tube />
        </group>
      ))}
    </>
  );
}

function WellPlate({ position }: { position: Vec3 }) {
  const wells = Array.from({ length: 96 }, (_, i) => [((i % 12) - 5.5) * 0.009, (Math.floor(i / 12) - 3.5) * 0.009] as const);
  return (
    <group position={position}>
      <Static color="#ffffff" geoms={[box([0, 0, 0.0072], [0.0639, 0.04275, 0.0072])]} />
      {wells.map(([x, y], i) => (
        <mesh key={i} position={[x, y, 0.0146]} rotation={ALONG_Z}>
          <cylinderGeometry args={[0.0032, 0.0032, 0.0006, 12]} />
          <meshStandardMaterial color="#0f5e58" roughness={0.4} />
        </mesh>
      ))}
    </group>
  );
}

function Labware() {
  return (
    <>
      <TubeRack />
      <Static color="#c9d6d8" geoms={[box([0, REACH, 0.0375], [0.028, 0.028, 0.0175]), cyl([0, REACH, 0.0553], 0.0165, 0.0004, "#0c2126")]} />
      <WellPlate position={[-0.13, 0.33, BENCH_TOP]} />
      <group position={[0.38, 0.36, BENCH_TOP]}>
        <Glass position={[0, 0, 0.045]} r={0.035} half={0.045} color="#e6f1fb" opacity={0.35} open />
        <Glass position={[0, 0, 0.001]} r={0.035} half={0.001} color="#e6f1fb" opacity={0.5} />
        <Glass position={[0, 0, 0.026]} r={0.033} half={0.024} color="#9cc8f5" opacity={0.55} />
      </group>
      <group position={[-0.28, -0.12, BENCH_TOP]}>
        <Glass position={[0, 0, 0.0075]} r={0.045} half={0.0075} color="#e6f1fb" opacity={0.45} />
        <Glass position={[0, 0, 0.004]} r={0.042} half={0.003} color="#6fd6c8" opacity={0.5} />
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
    { t: 0, yaw: Math.PI / 4, p: 0.2, e: 1.6 },
    { t: 0.8, yaw: src, p: 0.5, e: 2.35 },
    { t: 1.3, yaw: src, p: 0.838, e: 2.303 },
    { t: 1.6, yaw: src, p: 0.838, e: 2.303 },
    { t: 2.1, yaw: src, p: 0.5, e: 2.35 },
    { t: 3.0, yaw: dst, p: 0.5, e: 2.35 },
    { t: 3.5, yaw: dst, p: 0.838, e: 2.303 },
    { t: 3.8, yaw: dst, p: 0.838, e: 2.303 },
    { t: 4.3, yaw: dst, p: 0.5, e: 2.35 },
    { t: 5.0, yaw: Math.PI / 4, p: 0.2, e: 1.6 },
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

const recolour = (body: Body): Body => ({
  ...body,
  geoms: body.geoms.map((g) => (g.color ? { ...g, color: TEAL } : g)),
  children: body.children?.map(recolour),
});

function BenchScene() {
  const root = useMemo(() => recolour(ROBOT_TEMPLATES.arm.build()), []);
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
      free.current.position.set(Math.cos(s.restingAt) * REACH, Math.sin(s.restingAt) * REACH, TUBE_Z);
    }
  });
  return (
    <>
      <Bench />
      <Labware />
      <AnimatedBody
        body={root}
        color="#e9eff0"
        pose={pose}
        extras={{ wrist: <group ref={held} position={[0, 0, 0.08]} rotation={[Math.PI, 0, 0]}><Tube liquid="#6fd6c8" /></group> }}
      />
      <group ref={free}>
        <Tube liquid="#6fd6c8" />
      </group>
    </>
  );
}

const DEMO = {
  label: "Tube rack to plate station",
  note: "Looping animation, not a trained policy",
  stats: [["Arm", "4 joints + gripper"], ["Plate", "SBS 96-well, 127.8 x 85.5 mm"], ["Tube", "50 mL, 30 x 115 mm"]],
  camera: [1.05, 0.72, 0.95] as Vec3,
  target: [0.08, 0.14, -0.12] as Vec3,
};

export default function DeploymentDemo() {
  return (
    <div className="overflow-hidden rounded-[6px] bg-white shadow-[0_0_0_1px_rgb(12_33_38/0.06),0_40px_80px_-40px_rgb(12_156_140/0.35)]">
      <div className="flex flex-wrap items-center gap-1 border-b border-line p-2">
        <span className="label flex h-9 items-center gap-2 px-4 text-ink">
          <span className="text-accent">Preview</span>
          {DEMO.label}
        </span>
        <span className="label ml-auto pr-3 text-[10px] text-neutral-400">Drag to orbit</span>
      </div>

      <div className="relative aspect-[16/9] w-full bg-[#f5f8f8]">
        <Canvas shadows camera={{ position: DEMO.camera, fov: 40 }} dpr={[1, 2]}>
          <color attach="background" args={["#f5f8f8"]} />
          <fog attach="fog" args={["#f5f8f8", 3, 9]} />
          <hemisphereLight args={["#ffffff", "#c9d6d8", 1.2]} />
          <directionalLight position={[1.5, 3, 1.2]} intensity={1.8} castShadow shadow-mapSize={[2048, 2048]} shadow-camera-left={-1.2} shadow-camera-right={1.2} shadow-camera-top={1.2} shadow-camera-bottom={-1.2} />
          <mesh position={[0, -0.8, 0]} rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
            <planeGeometry args={[60, 60]} />
            <meshStandardMaterial color="#e9eff0" />
          </mesh>
          <group rotation={[-Math.PI / 2, 0, 0]}>
            <BenchScene />
          </group>
          <ContactShadows position={[0, BENCH_TOP + 0.001, 0]} opacity={0.3} scale={3} blur={2.4} far={1} />
          <OrbitControls target={DEMO.target} enablePan={false} enableZoom={false} maxPolarAngle={Math.PI / 2 - 0.05} autoRotate autoRotateSpeed={0.35} />
        </Canvas>

        <div className="pointer-events-none absolute inset-0 p-4 font-mono text-[11px] text-white">
          <div className="flex items-start justify-between">
            <div className="rounded-lg bg-ink/70 px-2.5 py-1.5 backdrop-blur">
              <span className="mr-1.5 inline-block h-2 w-2 rounded-full bg-aqua align-middle" />
              Preview animation · Simulated bench
            </div>
            <div className="rounded-lg bg-ink/70 px-2.5 py-1.5 backdrop-blur">Illustrative, not a real deployment</div>
          </div>
          <div className="absolute bottom-4 left-4 right-4 flex flex-wrap items-end justify-between gap-2">
            <div className="rounded-lg bg-ink/70 px-2.5 py-1.5 backdrop-blur">{DEMO.note}</div>
            <div className="flex gap-2">
              {DEMO.stats.map(([k, v]) => (
                <div key={k} className="rounded-lg bg-ink/70 px-2.5 py-1.5 text-right backdrop-blur">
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
