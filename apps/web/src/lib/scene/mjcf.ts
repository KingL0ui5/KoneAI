import type { Body, Geom, SceneObject, Vec3 } from "./types";

const fmt = (n: number) => +n.toFixed(4);
const vec = (v: readonly number[]) => v.map(fmt).join(" ");

function rgba(hex: string): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex);
  if (!m) return "0.6 0.6 0.6 1";
  const n = parseInt(m[1], 16);
  return `${vec([(n >> 16) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255])} 1`;
}

const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") || "obj";

function geomXml(g: Geom, name: string, fallbackColor: string, pad: string): string {
  const attrs = [`name="${name}"`, `type="${g.shape}"`, `size="${vec(g.size)}"`];
  if (g.pos) attrs.push(`pos="${vec(g.pos)}"`);
  if (g.euler) attrs.push(`euler="${vec(g.euler)}"`);
  if (g.mass) attrs.push(`mass="${fmt(g.mass)}"`);
  attrs.push(`rgba="${rgba(g.color ?? fallbackColor)}"`);
  return `${pad}<geom ${attrs.join(" ")}/>`;
}

function bodyContents(body: Body, prefix: string, color: string, depth: number, joints: string[]): string[] {
  const pad = "  ".repeat(depth);
  const lines: string[] = [];
  if (body.joint) {
    const jn = `${prefix}_${slug(body.name)}`;
    joints.push(jn);
    const range = body.joint.range ? ` range="${vec(body.joint.range)}"` : "";
    lines.push(`${pad}<joint name="${jn}" type="${body.joint.type}" axis="${vec(body.joint.axis)}"${range}/>`);
  }
  body.geoms.forEach((g, i) => lines.push(geomXml(g, `${prefix}_${slug(body.name)}_g${i}`, color, pad)));
  for (const child of body.children ?? []) {
    lines.push(`${pad}<body name="${prefix}_${slug(child.name)}" pos="${vec(child.pos ?? [0, 0, 0])}">`);
    lines.push(...bodyContents(child, prefix, color, depth + 1, joints));
    lines.push(`${pad}</body>`);
  }
  return lines;
}

function rotateZ([x, y, z]: Vec3, deg: number): Vec3 {
  const r = (deg * Math.PI) / 180;
  return [x * Math.cos(r) - y * Math.sin(r), x * Math.sin(r) + y * Math.cos(r), z];
}

export function objectPrefix(o: SceneObject) {
  return `${slug(o.name)}_${o.id.slice(0, 4)}`;
}

export function toMjcf(objects: SceneObject[], model = "kone_scene"): string {
  const joints: string[] = [];
  const bodies = objects.flatMap((o) => {
    const prefix = objectPrefix(o);
    const offset = rotateZ(o.root.pos ?? [0, 0, 0], o.yaw);
    const pos: Vec3 = [o.position[0] + offset[0], o.position[1] + offset[1], o.position[2] + offset[2]];
    return [
      `    <body name="${prefix}" pos="${vec(pos)}" euler="0 0 ${fmt(o.yaw)}">`,
      ...(o.fixed ? [] : [`      <freejoint name="${prefix}_free"/>`]),
      ...bodyContents({ ...o.root, joint: undefined }, prefix, o.color, 3, joints),
      `    </body>`,
    ];
  });

  return [
    `<mujoco model="${model}">`,
    `  <compiler angle="degree"/>`,
    `  <option timestep="0.002" gravity="0 0 -9.81"/>`,
    `  <default>`,
    `    <joint damping="0.5" armature="0.01"/>`,
    `    <geom friction="1 0.005 0.0001" density="500"/>`,
    `  </default>`,
    `  <asset>`,
    `    <texture name="grid" type="2d" builtin="checker" rgb1=".12 .12 .14" rgb2=".18 .18 .2" width="512" height="512"/>`,
    `    <material name="grid" texture="grid" texrepeat="10 10" reflectance="0.1"/>`,
    `  </asset>`,
    `  <worldbody>`,
    `    <light pos="0 0 5" dir="0 0 -1" directional="true"/>`,
    `    <geom name="floor" type="plane" size="20 20 0.1" material="grid"/>`,
    ...bodies,
    `  </worldbody>`,
    ...(joints.length
      ? [`  <actuator>`, ...joints.map((j) => `    <motor name="${j}_motor" joint="${j}" gear="40" ctrlrange="-1 1" ctrllimited="true"/>`), `  </actuator>`]
      : []),
    `</mujoco>`,
    "",
  ].join("\n");
}
