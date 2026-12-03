import { OrbitControls } from "@react-three/drei";
import { Canvas, useThree, type ThreeEvent } from "@react-three/fiber";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, type ReactNode, type RefObject } from "react";
import { Matrix4, Plane, Quaternion, Raycaster, Vector2, Vector3, type InstancedMesh } from "three";
import type { BodyState, RenderBody, RenderManifest } from "@/lib/api";
import type { Vec3 } from "@/lib/scene/types";
import { buildScenery, type SceneryBox } from "@/lib/warehouse/scenery";
import CellView from "./CellView";

export type View = "cell" | "warehouse";
/** Converts a client x/y to a point on the floor, in MuJoCo coordinates. */
export type Project = (clientX: number, clientY: number) => Vec3 | null;

export type DragHandlers = {
  /** `at` follows the cursor on a horizontal plane through `start`, the point first grabbed (MuJoCo frame). */
  onDragMove: (body: RenderBody, at: Vec3, start: Vec3) => void;
  onDragEnd: (body: RenderBody, moved: boolean, e: { shift: boolean; cameraDir: Vec3 }) => void;
};

const toMj = (v: Vector3): Vec3 => [v.x, -v.z, v.y];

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
    const [pos, target] =
      view === "cell" ? [new Vector3(4.6, 3.4, 4.4), new Vector3(0.5, 0.8, -0.6)] : [new Vector3(side * 0.45, side * 0.55, 12), new Vector3(0, 0, -(side / 2 - 5))];
    camera.position.copy(pos);
    controls.target.copy(target);
    controls.update();
    // side is read only when switching views, so editing the floor area doesn't yank the camera.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, controls, camera]);
  return null;
}

function Interaction({ manifest, live, offsets, interactive, glow, handlers, project }: CellProps & { project?: RefObject<Project | null> }) {
  const { camera, gl } = useThree();
  const controls = useThree((s) => s.controls) as unknown as { enabled: boolean } | null;
  const ray = useMemo(() => new Raycaster(), []);

  const cast = useCallback(
    (clientX: number, clientY: number, plane: Plane) => {
      const r = gl.domElement.getBoundingClientRect();
      ray.setFromCamera(new Vector2(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1), camera);
      return ray.ray.intersectPlane(plane, new Vector3());
    },
    [camera, gl, ray],
  );

  useEffect(() => {
    if (!project) return;
    const floor = new Plane(new Vector3(0, 1, 0), 0);
    project.current = (x, y) => {
      const hit = cast(x, y, floor);
      return hit && toMj(hit);
    };
    return () => {
      project.current = null;
    };
  }, [project, cast]);

  const onPointerDown = useCallback(
    (body: RenderBody, e: ThreeEvent<PointerEvent>) => {
      if (!handlers || e.button !== 0) return;
      e.stopPropagation();
      const start = e.point.clone();
      const plane = new Plane(new Vector3(0, 1, 0), -start.y);
      const shift = e.shiftKey;
      let moved = false;
      if (controls) controls.enabled = false;
      document.body.style.cursor = "grabbing";
      const move = (ev: PointerEvent) => {
        const hit = cast(ev.clientX, ev.clientY, plane);
        if (!hit) return;
        moved ||= hit.distanceTo(start) > 0.03;
        if (moved) handlers.onDragMove(body, toMj(hit), toMj(start));
      };
      const up = () => {
        window.removeEventListener("pointermove", move);
        if (controls) controls.enabled = true;
        document.body.style.cursor = "";
        handlers.onDragEnd(body, moved, { shift, cameraDir: toMj(camera.getWorldDirection(new Vector3())) });
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up, { once: true });
    },
    [handlers, controls, cast, camera],
  );

  return <CellView manifest={manifest} live={live} offsets={offsets} interactive={interactive} glow={glow} onPointerDown={onPointerDown} />;
}

type CellProps = {
  manifest: RenderManifest;
  live?: RefObject<BodyState | null>;
  offsets?: RefObject<Record<string, [number, number]>>;
  interactive?: (body: RenderBody) => boolean;
  glow?: (body: RenderBody) => boolean;
  handlers?: DragHandlers;
};

export default function WarehouseViewport({
  view,
  brief,
  project,
  onMiss,
  children,
  ...cell
}: CellProps & { view: View; brief: { floor_area_m2: number; aisles: number }; project?: RefObject<Project | null>; onMiss?: () => void; children?: ReactNode }) {
  const scenery = useMemo(() => buildScenery(brief), [brief.floor_area_m2, brief.aisles]);

  return (
    <Canvas shadows camera={{ position: [4.6, 3.4, 4.4], fov: 45, near: 0.05, far: 400 }} onPointerMissed={onMiss}>
      <color attach="background" args={["#f4f4f1"]} />
      <fog attach="fog" args={["#f4f4f1", 40, 160]} />
      <hemisphereLight args={["#ffffff", "#d9d6cc", 1.2]} />
      <directionalLight position={[4, 9, 5]} intensity={1.5} castShadow shadow-mapSize={[2048, 2048]} shadow-camera-left={-7} shadow-camera-right={7} shadow-camera-top={7} shadow-camera-bottom={-7} />

      {/* MuJoCo z-up → three.js y-up */}
      <group rotation={[-Math.PI / 2, 0, 0]}>
        <Boxes boxes={[scenery.floor]} color="#e6e4dc" />
        <Boxes boxes={scenery.walls} color="#f0efea" />
        <Boxes boxes={scenery.posts} color="#2f4a8a" />
        <Boxes boxes={scenery.boards} color="#e8742a" />
        <Boxes boxes={scenery.stock} color="#c9a26b" />
        <Boxes boxes={scenery.tape} color="#f5c518" />
        <Interaction {...cell} project={project} />
        {children}
      </group>

      <OrbitControls makeDefault maxPolarAngle={Math.PI / 2 - 0.02} minDistance={1} maxDistance={scenery.side * 1.5} />
      <CameraRig view={view} side={scenery.side} />
    </Canvas>
  );
}
