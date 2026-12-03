import { Grid, OrbitControls, TransformControls } from "@react-three/drei";
import { Canvas, useThree } from "@react-three/fiber";
import { useEffect, useRef, useState, type RefObject } from "react";
import { Euler, Plane, Raycaster, Vector2, Vector3, type Group } from "three";
import { BUILTIN_ASSETS } from "@/lib/scene/library";
import { useSim } from "@/lib/scene/store";
import type { Vec3 } from "@/lib/scene/types";
import SceneObjectView from "./SceneObjectView";

export const ASSET_MIME = "application/x-kone-asset";
type Project = (clientX: number, clientY: number) => Vec3 | null;

/** Projects a screen point onto the floor and converts three's y-up world into MuJoCo z-up coordinates. */
function DropProjector({ project }: { project: RefObject<Project | null> }) {
  const { camera, gl } = useThree();
  useEffect(() => {
    const floor = new Plane(new Vector3(0, 1, 0), 0);
    const ray = new Raycaster();
    project.current = (x, y) => {
      const r = gl.domElement.getBoundingClientRect();
      ray.setFromCamera(new Vector2(((x - r.left) / r.width) * 2 - 1, -((y - r.top) / r.height) * 2 + 1), camera);
      const hit = ray.ray.intersectPlane(floor, new Vector3());
      return hit ? [+hit.x.toFixed(2), +(-hit.z).toFixed(2), 0] : null;
    };
  }, [camera, gl, project]);
  return null;
}

type Mode = "translate" | "rotate";

export default function Viewport() {
  const { objects, selectedId, select, updateObject, removeObject, addFromAsset, generatedAssets } = useSim();
  const [selectedGroup, setSelectedGroup] = useState<Group | null>(null);
  const [mode, setMode] = useState<Mode>("translate");
  const [dragOver, setDragOver] = useState(false);
  const project = useRef<Project | null>(null);
  const selected = objects.find((o) => o.id === selectedId);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input, textarea")) return;
      const id = useSim.getState().selectedId;
      if (e.key === "Escape") select(null);
      if (!id) return;
      if (e.key === "Delete" || e.key === "Backspace") removeObject(id);
      if (e.key === "g" || e.key === "t") setMode("translate");
      if (e.key === "r") setMode("rotate");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [select, removeObject]);

  const commitTransform = () => {
    if (!selectedGroup || !selectedId) return;
    const p = selectedGroup.position;
    const yaw = (new Euler().setFromQuaternion(selectedGroup.quaternion).z * 180) / Math.PI;
    updateObject(selectedId, { position: [+p.x.toFixed(3), +p.y.toFixed(3), Math.max(0, +p.z.toFixed(3))], yaw: +yaw.toFixed(1) });
  };

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    const key = e.dataTransfer.getData(ASSET_MIME);
    const asset = [...BUILTIN_ASSETS, ...generatedAssets].find((a) => a.key === key);
    if (asset) addFromAsset(asset, project.current?.(e.clientX, e.clientY) ?? undefined);
  };

  return (
    <div
      className={`relative h-full w-full ${dragOver ? "ring-2 ring-inset ring-accent" : ""}`}
      onDragOver={(e) => {
        if (!e.dataTransfer.types.includes(ASSET_MIME)) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "copy";
        setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={onDrop}
    >
      <Canvas shadows camera={{ position: [4, 3.2, 4.5], fov: 45 }} onPointerMissed={() => select(null)}>
        <color attach="background" args={["#f4f4f1"]} />
        <hemisphereLight args={["#ffffff", "#d9d6cc", 1.1]} />
        <directionalLight position={[5, 8, 4]} intensity={1.6} castShadow shadow-mapSize={[2048, 2048]} shadow-camera-left={-10} shadow-camera-right={10} shadow-camera-top={10} shadow-camera-bottom={-10} />
        <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.001, 0]} receiveShadow>
          <planeGeometry args={[60, 60]} />
          <meshStandardMaterial color="#eef0ea" />
        </mesh>
        <Grid infiniteGrid cellSize={0.5} sectionSize={2} cellColor="#e2e4de" sectionColor="#c9ccc3" fadeDistance={35} />

        <group rotation={[-Math.PI / 2, 0, 0]}>
          {objects.map((o) => (
            <SceneObjectView key={o.id} object={o} selected={o.id === selectedId} onSelect={select} ref={o.id === selectedId ? setSelectedGroup : undefined} />
          ))}
        </group>

        {selected && selectedGroup && (
          <TransformControls
            object={selectedGroup}
            mode={mode}
            space="world"
            showX={mode === "translate"}
            showZ={mode === "translate"}
            translationSnap={0.05}
            rotationSnap={Math.PI / 12}
            onMouseUp={commitTransform}
          />
        )}
        <OrbitControls makeDefault maxPolarAngle={Math.PI / 2 - 0.02} target={[0, 0.4, 0]} />
        <DropProjector project={project} />
      </Canvas>

      {!objects.length && (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
          <div className="rounded-xl border border-dashed border-black/15 px-6 py-4 text-center text-sm text-neutral-500">
            Drag robots and props here, or ask the copilot →
          </div>
        </div>
      )}

      {selected && (
        <div className="absolute left-3 top-3 flex items-center gap-1 rounded-xl border border-black/10 bg-white/90 p-1 text-xs backdrop-blur">
          <span className="px-2 font-medium">{selected.name}</span>
          {(["translate", "rotate"] as const).map((m) => (
            <button key={m} onClick={() => setMode(m)} className={`rounded-lg px-2 py-1 capitalize ${mode === m ? "bg-accent text-white" : "text-neutral-500 hover:bg-black/5"}`}>
              {m} <kbd className="opacity-60">{m === "translate" ? "G" : "R"}</kbd>
            </button>
          ))}
          <input
            type="color"
            value={selected.color}
            onChange={(e) => updateObject(selected.id, { color: e.target.value })}
            className="h-6 w-6 cursor-pointer rounded border-0 bg-transparent"
            title="Color"
          />
          <button onClick={() => updateObject(selected.id, { fixed: !selected.fixed })} className="rounded-lg px-2 py-1 text-neutral-500 hover:bg-black/5" title="Fixed objects have no free joint">
            {selected.fixed ? "Fixed" : "Free"}
          </button>
          <button onClick={() => removeObject(selected.id)} className="rounded-lg px-2 py-1 text-red-600 hover:bg-red-500/10">
            Delete
          </button>
        </div>
      )}

      <div className="pointer-events-none absolute bottom-3 left-3 text-[11px] text-neutral-500">
        {objects.length} object{objects.length === 1 ? "" : "s"} · drag to orbit · scroll to zoom · click to select
      </div>
    </div>
  );
}
