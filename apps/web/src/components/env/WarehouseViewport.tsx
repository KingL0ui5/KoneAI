import { OrbitControls } from "@react-three/drei";
import { Canvas, useThree } from "@react-three/fiber";
import { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { Matrix4, Quaternion, Vector3, type InstancedMesh } from "three";
import { AnimatedBody, Static, type Pose } from "@/components/three/robot";
import { buildScenery, type SceneryBox } from "@/lib/warehouse/scenery";
import { buildStation, TABLE_H } from "@/lib/warehouse/station";
import { useEnv } from "@/lib/warehouse/store";

export type View = "station" | "warehouse";

/** Idle motion swinging between tote and carton. A preview only, not a trained policy. */
const idlePose: Pose = (name, t) => {
  const s = Math.sin(t * 0.8);
  switch (name) {
    case "shoulder_pan":
      return 0.45 * s;
    case "shoulder_lift":
      return 0.75;
    case "elbow_flex":
      return 1.15 + 0.15 * Math.cos(t * 1.6);
    case "wrist_flex":
      return 0.9;
    case "gripper":
      return 0.2 + 0.4 * Math.max(0, s);
  }
};

/** One draw call per colour: scaled unit cubes, so even a large warehouse stays cheap. */
function Boxes({ boxes, color }: { boxes: SceneryBox[]; color: string }) {
  const ref = useRef<InstancedMesh>(null);
  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const m = new Matrix4();
    const q = new Quaternion();
    boxes.forEach((b, i) => mesh.setMatrixAt(i, m.compose(new Vector3(...b.pos), q, new Vector3(...b.size))));
    mesh.instanceMatrix.needsUpdate = true;
  }, [boxes]);
  return (
    <instancedMesh key={boxes.length} ref={ref} args={[undefined, undefined, boxes.length]} frustumCulled={false} receiveShadow>
      <boxGeometry />
      <meshStandardMaterial color={color} roughness={0.8} />
    </instancedMesh>
  );
}

/** Moves the camera when the view changes. Positions are three.js (y-up); MuJoCo y maps to three -z. */
function CameraRig({ view, side }: { view: View; side: number }) {
  const camera = useThree((s) => s.camera);
  const controls = useThree((s) => s.controls) as unknown as { target: Vector3; update: () => void } | null;
  useEffect(() => {
    if (!controls) return;
    const centreZ = -(side / 2 - 4);
    const [pos, target] =
      view === "station"
        ? [new Vector3(1.2, 1.6, 1.9), new Vector3(0, TABLE_H, 0)]
        : [new Vector3(side * 0.45, side * 0.55, 10), new Vector3(0, 0, centreZ)];
    camera.position.copy(pos);
    controls.target.copy(target);
    controls.update();
    // side is read only when switching views, so editing the floor area doesn't yank the camera.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, controls, camera]);
  return null;
}

export default function WarehouseViewport({ view }: { view: View }) {
  const brief = useEnv((s) => s.brief);
  const arm = useEnv((s) => s.arm);
  const scenery = useMemo(() => buildScenery(brief), [brief]);
  const station = useMemo(() => buildStation(brief, arm), [brief, arm]);

  return (
    <Canvas shadows camera={{ position: [1.2, 1.6, 1.9], fov: 45, near: 0.02, far: 400 }}>
      <color attach="background" args={["#f4f4f1"]} />
      <fog attach="fog" args={["#f4f4f1", 40, 160]} />
      <hemisphereLight args={["#ffffff", "#d9d6cc", 1.2]} />
      <directionalLight position={[3, 6, 2]} intensity={1.5} castShadow shadow-mapSize={[2048, 2048]} shadow-camera-left={-3} shadow-camera-right={3} shadow-camera-top={3} shadow-camera-bottom={-3} />

      {/* MuJoCo z-up → three.js y-up */}
      <group rotation={[-Math.PI / 2, 0, 0]}>
        <Boxes boxes={[scenery.floor]} color="#e6e4dc" />
        <Boxes boxes={scenery.walls} color="#f0efea" />
        <Boxes boxes={scenery.posts} color="#2f4a8a" />
        <Boxes boxes={scenery.boards} color="#e8742a" />
        <Boxes boxes={scenery.stock} color="#c9a26b" />
        <Boxes boxes={scenery.tape} color="#f5c518" />

        {station.map((o) =>
          o.kind === "robot" ? (
            <group key={o.id} position={o.position}>
              <AnimatedBody body={o.root} color={o.color} pose={idlePose} />
            </group>
          ) : (
            <Static key={o.id} geoms={o.root.geoms} color={o.color} position={o.position} />
          ),
        )}
      </group>

      <OrbitControls makeDefault maxPolarAngle={Math.PI / 2 - 0.02} minDistance={0.3} maxDistance={scenery.side * 1.5} />
      <CameraRig view={view} side={scenery.side} />
    </Canvas>
  );
}
