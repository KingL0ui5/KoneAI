import type { ThreeEvent } from "@react-three/fiber";
import type { Ref } from "react";
import type { Group } from "three";
import type { Body, Geom, SceneObject } from "@/lib/scene/types";

const DEG = Math.PI / 180;
export const ALONG_Z: [number, number, number] = [Math.PI / 2, 0, 0];

export function GeomMesh({ geom, color, selected }: { geom: Geom; color: string; selected: boolean }) {
  const [a, b = a, c = a] = geom.size;
  const shape = (() => {
    switch (geom.shape) {
      case "box":
        return <boxGeometry args={[a * 2, b * 2, c * 2]} />;
      case "sphere":
        return <sphereGeometry args={[a, 32, 16]} />;
      case "cylinder":
        return <cylinderGeometry args={[a, a, b * 2, 32]} />;
      case "capsule":
        return <capsuleGeometry args={[a, b * 2, 8, 16]} />;
    }
  })();
  const euler = geom.euler ?? [0, 0, 0];
  return (
    <group position={geom.pos ?? [0, 0, 0]} rotation={[euler[0] * DEG, euler[1] * DEG, euler[2] * DEG]}>
      <mesh rotation={geom.shape === "cylinder" || geom.shape === "capsule" ? ALONG_Z : [0, 0, 0]} castShadow receiveShadow>
        {shape}
        <meshStandardMaterial
          color={geom.color ?? color}
          roughness={0.55}
          metalness={0.15}
          emissive={selected ? "#ff4f2e" : "#000000"}
          emissiveIntensity={selected ? 0.35 : 0}
        />
      </mesh>
    </group>
  );
}

function BodyView({ body, color, selected }: { body: Body; color: string; selected: boolean }) {
  return (
    <group position={body.pos ?? [0, 0, 0]}>
      {body.geoms.map((g, i) => (
        <GeomMesh key={i} geom={g} color={color} selected={selected} />
      ))}
      {body.children?.map((c) => <BodyView key={c.name} body={c} color={color} selected={selected} />)}
    </group>
  );
}

export default function SceneObjectView({
  object,
  selected,
  onSelect,
  ref,
}: {
  object: SceneObject;
  selected: boolean;
  onSelect: (id: string) => void;
  ref?: Ref<Group>;
}) {
  return (
    <group
      ref={ref}
      position={object.position}
      rotation={[0, 0, object.yaw * DEG]}
      onClick={(e: ThreeEvent<MouseEvent>) => {
        e.stopPropagation();
        onSelect(object.id);
      }}
    >
      <BodyView body={object.root} color={object.color} selected={selected} />
    </group>
  );
}
