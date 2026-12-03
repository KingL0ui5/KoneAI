import { useFrame, type ThreeEvent } from "@react-three/fiber";
import { useMemo, useRef, type RefObject } from "react";
import { Quaternion, Vector3, type Group } from "three";
import type { BodyState, RenderBody, RenderGeom, RenderManifest } from "@/lib/api";

const ALONG_Z: [number, number, number] = [Math.PI / 2, 0, 0];
/** Spare items wait far outside the cell until they are spawned; don't draw them there. */
const PARKED = 20;

function GeomMesh({ geom, glow }: { geom: RenderGeom; glow: boolean }) {
  const [a, b = a, c = a] = geom.size;
  const [qw, qx, qy, qz] = geom.quat;
  const [r, g, bl] = geom.rgba;
  const round = geom.type === "cylinder" || geom.type === "capsule";
  return (
    <group position={geom.pos} quaternion={[qx, qy, qz, qw]}>
      <mesh rotation={round ? ALONG_Z : [0, 0, 0]} castShadow receiveShadow>
        {geom.type === "box" && <boxGeometry args={[a * 2, b * 2, c * 2]} />}
        {geom.type === "sphere" && <sphereGeometry args={[a, 24, 12]} />}
        {geom.type === "cylinder" && <cylinderGeometry args={[a, a, b * 2, 32]} />}
        {geom.type === "capsule" && <capsuleGeometry args={[a, b * 2, 8, 16]} />}
        <meshStandardMaterial color={[r, g, bl]} roughness={0.6} metalness={0.1} emissive={glow ? "#ff4f2e" : "#000000"} emissiveIntensity={glow ? 0.4 : 0} />
      </mesh>
    </group>
  );
}

type Shared = {
  /** Latest streamed poses. When absent, bodies sit at the manifest's static poses. */
  live?: RefObject<BodyState | null>;
  /** Per-instance x/y offsets (metres, MuJoCo frame) applied while an object is being dragged in the editor. */
  offsets?: RefObject<Record<string, [number, number]>>;
  onPointerDown?: (body: RenderBody, e: ThreeEvent<PointerEvent>) => void;
  interactive?: (body: RenderBody) => boolean;
  glow?: (body: RenderBody) => boolean;
};

function BodyView({ body, rest, live, offsets, onPointerDown, interactive, glow }: Shared & { body: RenderBody; rest: BodyState[string] | undefined }) {
  const ref = useRef<Group>(null);
  const q = useMemo(() => new Quaternion(), []);
  const p = useMemo(() => new Vector3(), []);
  const started = useRef(false);
  const can = interactive?.(body) ?? false;

  useFrame(() => {
    const g = ref.current;
    const pose = live?.current?.[body.name] ?? rest;
    if (!g || !pose) return;
    const off = offsets?.current?.[body.instance];
    p.set(pose.pos[0] + (off?.[0] ?? 0), pose.pos[1] + (off?.[1] ?? 0), pose.pos[2]);
    q.set(pose.quat[1], pose.quat[2], pose.quat[3], pose.quat[0]);
    g.visible = pose.pos[0] < PARKED;
    if (live?.current && started.current && g.position.distanceTo(p) < 1) {
      // Smooth between the ~25 messages a second.
      g.position.lerp(p, 0.45);
      g.quaternion.slerp(q, 0.45);
    } else {
      g.position.copy(p);
      g.quaternion.copy(q);
      started.current = true;
    }
  });

  return (
    <group
      ref={ref}
      onPointerDown={can && onPointerDown ? (e) => onPointerDown(body, e) : undefined}
      onPointerOver={can ? () => (document.body.style.cursor = "grab") : undefined}
      onPointerOut={can ? () => (document.body.style.cursor = "") : undefined}
    >
      {body.geoms.map((geom, i) => (
        <GeomMesh key={i} geom={geom} glow={glow?.(body) ?? false} />
      ))}
    </group>
  );
}

/** Draws the compiled cell exactly as MuJoCo sees it. Lives inside the z-up group. */
export default function CellView({ manifest, ...shared }: Shared & { manifest: RenderManifest }) {
  return (
    <>
      {manifest.bodies.map((b) => (
        <BodyView key={b.name} body={b} rest={manifest.state[b.name]} {...shared} />
      ))}
    </>
  );
}
