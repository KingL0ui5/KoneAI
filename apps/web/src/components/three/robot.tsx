import { useFrame } from "@react-three/fiber";
import { useMemo, useRef, type ReactNode } from "react";
import { Vector3, type Group } from "three";
import { GeomMesh } from "@/components/studio/SceneObjectView";
import type { Body, Geom, Vec3 } from "@/lib/scene/types";

export type Pose = (joint: string, t: number) => number | undefined;

export function AnimatedBody({ body, color, pose, extras }: { body: Body; color: string; pose: Pose; extras?: Record<string, ReactNode> }) {
  const ref = useRef<Group>(null);
  const axis = useMemo(() => (body.joint ? new Vector3(...body.joint.axis).normalize() : null), [body]);
  useFrame(({ clock }) => {
    const a = axis && pose(body.name, clock.elapsedTime);
    if (ref.current && axis && a !== undefined && a !== null) ref.current.quaternion.setFromAxisAngle(axis, a);
  });
  return (
    <group ref={ref} position={body.pos ?? [0, 0, 0]}>
      {body.geoms.map((g, i) => (
        <GeomMesh key={i} geom={g} color={color} selected={false} />
      ))}
      {body.children?.map((c) => <AnimatedBody key={c.name} body={c} color={color} pose={pose} extras={extras} />)}
      {extras?.[body.name]}
    </group>
  );
}

export const Static = ({ geoms, color, position = [0, 0, 0] }: { geoms: Geom[]; color: string; position?: Vec3 }) => (
  <group position={position}>
    {geoms.map((g, i) => (
      <GeomMesh key={i} geom={g} color={color} selected={false} />
    ))}
  </group>
);

export const box = (pos: Vec3, size: Vec3, color?: string): Geom => ({ shape: "box", pos, size, color });

export function trotGait(freq = 1.7): Pose {
  return (name, t) => {
    const leg = name.slice(0, 2);
    const phase = t * Math.PI * 2 * freq + (leg === "fl" || leg === "br" ? 0 : Math.PI);
    if (name.endsWith("_hip")) return 0.38 * Math.sin(phase);
    if (name.endsWith("_knee")) return -0.35 - 0.4 * Math.max(0, Math.cos(phase));
  };
}
