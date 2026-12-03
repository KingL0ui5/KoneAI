import { useEffect, useImperativeHandle, useRef, useState, forwardRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { Pose, Scenery, Session } from "@/lib/api";
import { brainLabel, type SimBrain, type SimEvent, type SimManifest, type SimState, type SimStatus } from "@/lib/sim";

/**
 * `layout` is where every loose object (items, carton, labware) currently is, in MuJoCo coordinates.
 * `tablePoint` is the (x, y) on the table top, in MuJoCo coordinates, under a point of the screen; null when there is none.
 */
export type ViewportHandle = {
  send: (events: SimEvent[]) => void;
  layout: () => Record<string, Pose>;
  tablePoint: (clientX: number, clientY: number) => [number, number] | null;
};
const TABLE_Z = 0.75;
type Props = {
  session: Session | null;
  scenery: Scenery | null;
  onStatus: (status: SimStatus & { t: number }) => void;
  onManifest: (manifest: SimManifest) => void;
  onDisconnect: () => void;
  onDrag?: () => void;
};
type BodyView = { group: THREE.Group; pos: THREE.Vector3 | null; quat: THREE.Quaternion };

/**
 * Draws the lab room scenery and the station streamed from the sim server, and sends drags back.
 * Everything under `root` is in MuJoCo coordinates (z up); `root` is the only place that converts to three's y-up.
 */
/** Robot meshes already received, by "<robot>/<mesh>", and the robots they belong to. */
const MESH_CACHE = new Map<string, THREE.BufferGeometry>();
const MESHES_HELD = new Set<string>();

const LiveViewport = forwardRef<ViewportHandle, Props>(function LiveViewport({ session, scenery, onStatus, onManifest, onDisconnect, onDrag }, ref) {
  const mount = useRef<HTMLDivElement>(null);
  const world = useRef<{
    camera: THREE.PerspectiveCamera;
    canvas: HTMLCanvasElement;
    scenery: THREE.Group;
    station: THREE.Group;
    bodies: Map<string, BodyView>;
    draggable: Set<string>;
    fly: { t: number; from: THREE.Vector3; to: THREE.Vector3 } | null;
    marker: THREE.Group;
  } | null>(null);
  const socket = useRef<WebSocket | null>(null);
  const [brain, setBrain] = useState<SimBrain | null>(null); // who drives the arm, from the latest manifest
  const sessionId = useRef<string | null>(null);
  const callbacks = useRef({ onStatus, onManifest, onDisconnect, onDrag });
  callbacks.current = { onStatus, onManifest, onDisconnect, onDrag };

  const send = (events: SimEvent[]) => {
    const ws = socket.current;
    if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ schema: "sim_input/v1", session_id: sessionId.current, events }));
  };
  const layout = () => {
    const poses: Record<string, Pose> = {};
    for (const name of world.current?.draggable ?? []) {
      const b = world.current!.bodies.get(name);
      if (b?.pos) poses[name] = { pos: [b.pos.x, b.pos.y, b.pos.z], quat: [b.quat.w, b.quat.x, b.quat.y, b.quat.z] };
    }
    return poses;
  };
  const tablePoint = (clientX: number, clientY: number): [number, number] | null => {
    const w = world.current;
    const r = w?.canvas.getBoundingClientRect();
    if (!w || !r || !r.width || !r.height) return null;
    if (clientX < r.left || clientX > r.right || clientY < r.top || clientY > r.bottom) return null;
    const ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1), w.camera);
    // The table top is the plane y = TABLE_Z in three's frame; three (x, y, z) is MuJoCo (x, -z, y).
    const p = ray.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), -TABLE_Z), new THREE.Vector3());
    return p && Number.isFinite(p.x) && Number.isFinite(p.z) ? [p.x, -p.z] : null;
  };
  useImperativeHandle(ref, () => ({ send, layout, tablePoint }));

  useEffect(() => {
    const el = mount.current!;
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.shadowMap.enabled = true;
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    scene.background = new THREE.Color("#eef3f4");
    scene.fog = new THREE.Fog("#eef3f4", 40, 140);
    const camera = new THREE.PerspectiveCamera(45, 1, 0.02, 400);
    camera.position.set(0.75, 1.45, 0.75);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.set(0.1, 0.8, 0);
    controls.maxPolarAngle = Math.PI / 2 - 0.02;
    scene.add(new THREE.HemisphereLight("#fbfdff", "#dce6e6", 1.6), new THREE.AmbientLight("#f4faff", 0.35));
    const sun = new THREE.DirectionalLight("#f4faff", 1.2);
    sun.position.set(1.5, 4, 2);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    Object.assign(sun.shadow.camera, { left: -1.5, right: 1.5, top: 1.5, bottom: -1.5 });
    scene.add(sun);
    const root = new THREE.Group();
    root.rotation.x = -Math.PI / 2;
    const sceneryGroup = new THREE.Group();
    const station = new THREE.Group();
    root.add(sceneryGroup, station);
    scene.add(root);
    const bodies = new Map<string, BodyView>();
    // Pipetting target marker (MuJoCo frame, under root): a ring and a short beam over the current well or tube.
    const marker = new THREE.Group();
    const markMat = new THREE.MeshBasicMaterial({ color: "#14a39a", transparent: true, opacity: 0.95, depthTest: false });
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.008, 0.0013, 12, 48), markMat);
    const disc = new THREE.Mesh(new THREE.CircleGeometry(0.008, 32), new THREE.MeshBasicMaterial({ color: "#14a39a", transparent: true, opacity: 0.22, depthTest: false }));
    const beam = new THREE.Mesh(new THREE.CylinderGeometry(0.0007, 0.0007, 0.05, 8), new THREE.MeshBasicMaterial({ color: "#14a39a", transparent: true, opacity: 0.45, depthTest: false }));
    beam.rotation.x = Math.PI / 2;
    beam.position.z = 0.025;
    for (const m of [ring, disc, beam]) m.renderOrder = 10;
    marker.add(ring, disc, beam);
    marker.visible = false;
    root.add(marker);
    const w = { camera, canvas: renderer.domElement, scenery: sceneryGroup, station, bodies, draggable: new Set<string>(), fly: null as { t: number; from: THREE.Vector3; to: THREE.Vector3 } | null, marker };
    world.current = w;

    const resize = () => {
      renderer.setSize(el.clientWidth, el.clientHeight);
      camera.aspect = el.clientWidth / Math.max(el.clientHeight, 1);
      camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(el);
    resize();

    // Dragging: pick a draggable body, slide it on a horizontal plane, send its target at ~30 Hz.
    const ray = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
    let drag: { body: string; offset: THREE.Vector3 } | null = null;
    let lastSend = 0;
    const aim = (e: PointerEvent) => {
      const r = renderer.domElement.getBoundingClientRect();
      pointer.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
      ray.setFromCamera(pointer, camera);
    };
    const toMujoco = (v: THREE.Vector3) => new THREE.Vector3(v.x, -v.z, v.y);
    const down = (e: PointerEvent) => {
      aim(e);
      const hit = ray.intersectObjects(station.children, true).find((h) => w.draggable.has(h.object.userData.body));
      if (!hit) return;
      const body = hit.object.userData.body as string;
      plane.constant = -hit.point.y;
      drag = { body, offset: bodies.get(body)!.group.position.clone().sub(toMujoco(hit.point)) };
      controls.enabled = false;
      renderer.domElement.setPointerCapture(e.pointerId);
    };
    const move = (e: PointerEvent) => {
      if (!drag || performance.now() - lastSend < 33) return;
      aim(e);
      const p = ray.ray.intersectPlane(plane, new THREE.Vector3());
      const view = bodies.get(drag.body);
      if (!p || !view?.pos) return;
      const m = toMujoco(p).add(drag.offset);
      lastSend = performance.now();
      const carton = drag.body.startsWith("carton");
      send([{ type: "drag", body: drag.body, target_pos: [m.x, m.y, carton ? TABLE_Z : Math.max(view.pos.z, 0.81)] }]);
      callbacks.current.onDrag?.();
    };
    const up = () => {
      drag = null;
      controls.enabled = true;
    };
    renderer.domElement.addEventListener("pointerdown", down);
    renderer.domElement.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);

    let frame = 0;
    const animate = () => {
      frame = requestAnimationFrame(animate);
      for (const b of bodies.values()) {
        if (!b.pos) continue;
        b.group.position.lerp(b.pos, 0.4); // smooth between 25 Hz messages
        b.group.quaternion.slerp(b.quat, 0.4);
      }
      if (marker.visible) {
        const k = 1 + 0.25 * Math.sin(performance.now() / 160);
        ring.scale.setScalar(k);
        disc.scale.setScalar(k);
      }
      if (w.fly) {
        w.fly.t = Math.min(w.fly.t + 0.01, 1);
        camera.position.lerpVectors(w.fly.from, w.fly.to, 1 - Math.pow(1 - w.fly.t, 3));
        if (w.fly.t >= 1) w.fly = null;
      }
      for (const g of sceneryGroup.children) if (g.userData.open) g.visible = (g.userData.open as THREE.Plane).distanceToPoint(camera.position) > 0;
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      window.removeEventListener("pointerup", up);
      controls.dispose();
      renderer.dispose();
      el.removeChild(renderer.domElement);
      world.current = null;
    };
  }, []);

  // Lab room scenery: drawn only, never simulated. Then fly from the open side of the room into the station.
  // The room is the same for every scene, so it is built (and the camera flown in) once: rebuilding the scene,
  // for example to swap the robot, leaves the view where the user put it.
  useEffect(() => {
    const w = world.current;
    if (!w || !scenery || w.scenery.children.length) return;
    w.scenery.traverse((o) => {
      if (!(o instanceof THREE.Mesh)) return;
      o.geometry.dispose();
      (o.material as THREE.Material).dispose();
      if (o instanceof THREE.InstancedMesh) o.dispose();
    });
    w.scenery.clear();
    // The room has a fixed size (7 m x 6 m x 2.8 m) around the station; the far walls are x = X0 and y = Y1.
    const [X0, X1, Y0, Y1, H] = [-2.5, 4.5, -3.5, 2.5, 2.8];
    const [CX, CY] = [(X0 + X1) / 2, (Y0 + Y1) / 2];
    const WHITE = "#f7fafa", CABINET = "#e9eff0", PALE = "#dce6e6", GREY = "#c9d6d8", STEEL = "#b8c4c8", INK = "#0c2126", TEAL = "#0c9c8c", AQUA = "#6fd6c8", BLUE = "#9cc8f5";
    // One part is [x, y, z, sx, sy, sz, colour, rotX, rotY] with (x, y, z) its centre; parts sharing a shape and material are one instanced draw.
    type Part = [number, number, number, number, number, number, string, number?, number?];
    const box = new THREE.BoxGeometry(1, 1, 1);
    const cylinder = new THREE.CylinderGeometry(1, 1, 1, 20).rotateX(Math.PI / 2); // along z; scale is (radius, radius, height)
    const quad = new THREE.PlaneGeometry(1, 1);
    const m4 = new THREE.Matrix4();
    const quat = new THREE.Quaternion();
    const euler = new THREE.Euler();
    const tint = new THREE.Color();
    const instanced = (parent: THREE.Object3D, geometry: THREE.BufferGeometry, parts: Part[], material: THREE.MeshStandardMaterialParameters = {}) => {
      const mesh = new THREE.InstancedMesh(geometry, new THREE.MeshStandardMaterial({ roughness: 0.6, ...material }), parts.length);
      parts.forEach(([x, y, z, sx, sy, sz, colour, rx = 0, ry = 0], i) => {
        mesh.setMatrixAt(i, m4.compose(new THREE.Vector3(x, y, z), quat.setFromEuler(euler.set(rx, ry, 0)), new THREE.Vector3(sx, sy, sz)));
        mesh.setColorAt(i, tint.set(colour));
      });
      mesh.receiveShadow = true;
      parent.add(mesh);
    };

    // Shell: floor with a tile grid, walls and ceiling that only render from inside, skirting, ceiling light panels.
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(X1 - X0, Y1 - Y0), new THREE.MeshStandardMaterial({ color: PALE, roughness: 0.75 }));
    floor.position.set(CX, CY, 0);
    floor.receiveShadow = true;
    const walls = new THREE.Mesh(new THREE.BoxGeometry(X1 - X0, Y1 - Y0, H + 0.02), new THREE.MeshStandardMaterial({ color: "#eef2f3", emissive: "#eef2f3", emissiveIntensity: 0.25, roughness: 0.9, side: THREE.BackSide }));
    walls.position.set(CX, CY, H / 2 - 0.01);
    w.scenery.add(floor, walls);
    const lines: Part[] = [];
    for (let x = X0 + 0.6; x < X1 - 0.01; x += 0.6) lines.push([x, CY, 0.001, 0.008, Y1 - Y0, 0.002, GREY]);
    for (let y = Y0 + 0.6; y < Y1 - 0.01; y += 0.6) lines.push([CX, y, 0.001, X1 - X0, 0.008, 0.002, GREY]);
    instanced(w.scenery, box, lines);
    const half = Math.PI / 2;
    instanced(w.scenery, quad, [
      [CX, Y1 - 0.005, 0.06, X1 - X0, 0.12, 1, "#c5d3d8", half],
      [CX, Y0 + 0.005, 0.06, X1 - X0, 0.12, 1, "#c5d3d8", -half],
      [X0 + 0.005, CY, 0.06, 0.12, Y1 - Y0, 1, "#c5d3d8", 0, half],
      [X1 - 0.005, CY, 0.06, 0.12, Y1 - Y0, 1, "#c5d3d8", 0, -half],
    ]);
    const panels: Part[] = [];
    for (const x of [-1.8, 0, 1.8]) for (const y of [-1.5, 1.5]) panels.push([CX + x, CY + y, H - 0.005, 1.2, 0.6, 1, "#ffffff", Math.PI]);
    instanced(w.scenery, quad, panels, { emissive: "#ffffff", emissiveIntensity: 1 });

    // Furniture stands against the two far walls, one group per wall. A group is hidden while the camera is behind
    // its front (see the render loop), so nothing drawn here can come between the camera and the station.
    // `u` runs along the wall, with the corner the two walls share at u = 3 on wall A and u = -3.3 on wall B; `d` is the distance out from the wall.
    const onA = (u: number, d: number, z: number, su: number, sd: number, sz: number, colour: string): Part => [X0 + d, u + Y1 - 3, z, sd, su, sz, colour];
    const onB = (u: number, d: number, z: number, su: number, sd: number, sz: number, colour: string): Part => [u + X0 + 3.3, Y1 - d, z, su, sd, sz, colour];
    for (const [on, open] of [[onA, new THREE.Plane(new THREE.Vector3(1, 0, 0), -X0 - 1.3)], [onB, new THREE.Plane(new THREE.Vector3(0, 0, 1), Y1 - 1.2)]] as const) {
      const sideA = on === onA;
      const group = new THREE.Group();
      group.userData.open = open;
      const boxes: Part[] = [];
      const rounds: Part[] = [];
      const glass: Part[] = [];
      const bottles: Part[] = [];
      // Cylinders follow `on` in position only: their scale is (radius, radius, height) on either wall.
      const round = (u: number, d: number, z: number, r: number, h: number, colour: string, rx = 0): Part => {
        const [x, y] = on(u, d, z, 0, 0, 0, colour);
        return [x, y, z, r, r, h, colour, rx];
      };
      const bench = (u0: number, u1: number) => {
        const [mid, len] = [(u0 + u1) / 2, u1 - u0];
        boxes.push(on(mid, 0.33, 0.05, len, 0.66, 0.1, STEEL), on(mid, 0.355, 0.48, len, 0.71, 0.76, CABINET), on(mid, 0.375, 0.88, len + 0.02, 0.75, 0.04, WHITE));
        boxes.push(on(mid, 0.712, 0.7, len, 0.004, 0.008, STEEL));
        const doors = Math.round(len / 0.55);
        for (let i = 0; i < doors; i++) {
          const c = u0 + ((i + 0.5) * len) / doors;
          if (i) boxes.push(on(u0 + (i * len) / doors, 0.712, 0.48, 0.008, 0.004, 0.76, STEEL));
          boxes.push(on(c, 0.72, 0.78, 0.14, 0.02, 0.014, INK), on(c + (i % 2 ? -0.2 : 0.2), 0.72, 0.56, 0.014, 0.02, 0.14, INK));
        }
      };
      const stool = (u: number, d: number, colour: string) => rounds.push(round(u, d, 0.015, 0.2, 0.03, STEEL), round(u, d, 0.32, 0.022, 0.6, STEEL), round(u, d, 0.65, 0.17, 0.06, colour));
      const bottle = (u: number, d: number, z: number, i: number) => {
        const h = 0.12 + 0.03 * ((i * 7) % 3);
        const r = 0.032 + 0.006 * (i % 2);
        bottles.push(round(u, d, z + h / 2, r, h, [BLUE, AQUA, WHITE, BLUE, TEAL][i % 5]));
        rounds.push(round(u, d, z + h + 0.015, r * 0.6, 0.03, INK));
      };
      if (sideA) {
        bench(-2.6, 0.7);
        stool(-0.7, 1.0, TEAL);
        // Window strip above the bench.
        const pane = new THREE.Mesh(quad, new THREE.MeshStandardMaterial({ color: "#cfe6fa", emissive: "#cfe6fa", emissiveIntensity: 0.9 }));
        pane.position.set(X0 + 0.006, -0.95 + Y1 - 3, 1.8);
        pane.rotation.y = half;
        pane.scale.set(0.9, 3, 1);
        group.add(pane);
        for (const z of [1.33, 2.27]) boxes.push(on(-0.95, 0.02, z, 3.08, 0.04, 0.04, WHITE));
        for (const u of [-2.47, -1.45, -0.45, 0.57]) boxes.push(on(u, 0.02, 1.8, 0.04, 0.04, 0.9, WHITE));
        // Centrifuge and a tube rack on the bench.
        boxes.push(on(-1.7, 0.4, 1.03, 0.44, 0.42, 0.26, CABINET), on(-1.7, 0.612, 1.0, 0.16, 0.004, 0.07, INK), on(-1.56, 0.612, 0.95, 0.03, 0.006, 0.03, AQUA));
        rounds.push(round(-1.7, 0.4, 1.18, 0.185, 0.04, GREY), round(-1.7, 0.4, 1.205, 0.05, 0.02, TEAL));
        boxes.push(on(-0.5, 0.4, 0.94, 0.24, 0.1, 0.08, TEAL), on(0.2, 0.3, 0.98, 0.2, 0.26, 0.16, GREY));
        for (let i = 0; i < 4; i++) bottle(-2.4 + i * 0.1, 0.18, 0.9, i);
        // Fume hood: base cabinet, dark lined chamber, head box, half-raised glass sash, exhaust duct.
        const [hu, hw] = [1.55, 1.3];
        boxes.push(on(hu, 0.38, 0.05, hw, 0.76, 0.1, STEEL), on(hu, 0.4, 0.5, hw, 0.8, 0.8, CABINET), on(hu, 0.4, 0.92, hw, 0.8, 0.04, GREY));
        boxes.push(on(hu, 0.802, 0.5, 0.008, 0.004, 0.8, STEEL), on(hu - 0.08, 0.81, 0.6, 0.014, 0.02, 0.14, INK), on(hu + 0.08, 0.81, 0.6, 0.014, 0.02, 0.14, INK));
        for (const s of [-1, 1]) boxes.push(on(hu + s * (hw / 2 - 0.03), 0.4, 1.67, 0.06, 0.8, 1.46, WHITE), on(hu + s * (hw / 2 - 0.065), 0.4, 1.45, 0.01, 0.78, 1.02, INK));
        boxes.push(on(hu, 0.02, 1.45, hw - 0.12, 0.04, 1.02, INK), on(hu, 0.4, 0.945, hw - 0.14, 0.76, 0.01, INK), on(hu, 0.4, 2.18, hw - 0.12, 0.8, 0.44, WHITE));
        boxes.push(on(hu - 0.35, 0.802, 2.2, 0.2, 0.004, 0.08, INK), on(hu + 0.4, 0.802, 2.2, 0.05, 0.006, 0.05, AQUA), on(hu, 0.77, 1.32, hw - 0.12, 0.03, 0.04, STEEL));
        glass.push(on(hu, 0.77, 1.65, hw - 0.12, 0.012, 0.62, BLUE));
        rounds.push(round(hu, 0.4, 2.6, 0.14, 0.4, STEEL));
        for (let i = 0; i < 3; i++) bottle(hu - 0.3 + i * 0.14, 0.3, 0.95, i + 2);
      } else {
        bench(-3.3, 1.3);
        stool(-0.4, 1.0, AQUA);
        // Sink: steel rim, dark basin, tap made of a riser and an angled spout.
        boxes.push(on(0.6, 0.42, 0.901, 0.58, 0.46, 0.004, STEEL), on(0.6, 0.42, 0.903, 0.5, 0.38, 0.004, INK));
        rounds.push(round(0.6, 0.12, 1.03, 0.013, 0.26, STEEL), round(0.6, 0.195, 1.14, 0.011, 0.17, STEEL, 1.83));
        // Wall shelves with reagent bottles and boxes.
        for (const [z, n] of [[1.45, 22], [1.85, 14]]) {
          boxes.push(on(-0.9, 0.14, z, 4.3, 0.28, 0.03, WHITE));
          for (const u of [-2.9, -1.9, -0.9, 0.1, 1.1]) boxes.push(on(u, 0.12, z - 0.07, 0.03, 0.24, 0.11, STEEL));
          for (let i = 0; i < n; i++) bottle(-2.9 + i * 0.17 + (i % 3) * 0.01, 0.14, z + 0.015, i + (z > 1.5 ? 3 : 0));
        }
        boxes.push(on(-0.2, 0.14, 1.955, 0.34, 0.22, 0.18, CABINET), on(0.2, 0.14, 1.935, 0.3, 0.22, 0.14, TEAL), on(0.62, 0.14, 1.965, 0.36, 0.22, 0.2, GREY), on(0.98, 0.14, 1.925, 0.24, 0.2, 0.12, AQUA));
        // Benchtop analyser, microscope, tube rack and a few bottles.
        boxes.push(on(-2.0, 0.36, 1.08, 0.52, 0.46, 0.36, WHITE), on(-2.12, 0.592, 1.14, 0.2, 0.004, 0.12, INK), on(-1.82, 0.592, 1.0, 0.03, 0.006, 0.03, AQUA));
        boxes.push(on(-1.0, 0.36, 0.915, 0.15, 0.22, 0.03, INK), on(-1.0, 0.28, 1.06, 0.04, 0.05, 0.26, CABINET), on(-1.0, 0.39, 1.03, 0.12, 0.12, 0.012, INK), on(-1.0, 0.36, 1.2, 0.06, 0.16, 0.06, CABINET));
        rounds.push(round(-1.0, 0.4, 1.14, 0.015, 0.07, STEEL), round(-1.0, 0.46, 1.26, 0.014, 0.1, INK, -0.6));
        boxes.push(on(-0.3, 0.4, 0.94, 0.26, 0.1, 0.08, TEAL));
        for (let i = 0; i < 4; i++) bottle(-1.5 + i * 0.1, 0.16, 0.9, i + 1);
        // Tall fridge/freezer.
        boxes.push(on(1.875, 0.33, 0.03, 0.75, 0.66, 0.06, INK), on(1.875, 0.35, 1.005, 0.75, 0.7, 1.89, WHITE), on(1.875, 0.702, 1.25, 0.75, 0.004, 0.012, STEEL));
        boxes.push(on(1.57, 0.715, 1.55, 0.025, 0.03, 0.4, STEEL), on(1.57, 0.715, 0.95, 0.025, 0.03, 0.4, STEEL), on(1.95, 0.702, 1.75, 0.16, 0.004, 0.06, INK), on(2.08, 0.703, 1.75, 0.02, 0.004, 0.02, AQUA));
      }
      instanced(group, box, boxes);
      instanced(group, cylinder, rounds);
      if (glass.length) instanced(group, box, glass, { transparent: true, opacity: 0.35, roughness: 0.1 });
      instanced(group, cylinder, bottles, { transparent: true, opacity: 0.8, roughness: 0.2 });
      w.scenery.add(group);
    }
    // Approach from the open side of the room (x > 0, y < 0), where there is no furniture to pass through.
    w.camera.position.set(2.9, 2.6, 2.6);
    w.fly = { t: 0, from: w.camera.position.clone(), to: new THREE.Vector3(0.75, 1.45, 0.75) };
  }, [scenery]);

  // Live session: geometry once (sim_manifest/v1), then poses (sim_state/v1).
  useEffect(() => {
    if (!session) return;
    const ws = new WebSocket(`${session.wss_url}?token=${encodeURIComponent(session.token)}&have=${[...MESHES_HELD].join(",")}`);
    socket.current = ws;
    sessionId.current = session.session_id;
    ws.onmessage = (ev) => {
      const w = world.current;
      const msg = JSON.parse(ev.data) as SimManifest | SimState;
      if (!w) return;
      if (msg.schema === "sim_manifest/v1") {
        w.station.traverse((o) => {
          if (!(o instanceof THREE.Mesh)) return;
          if (!o.geometry.userData.cached) o.geometry.dispose();
          (o.material as THREE.Material).dispose();
        });
        w.station.clear();
        w.bodies.clear();
        w.draggable = new Set(msg.draggable);
        // One geometry per mesh, kept for the life of the page: geoms that share a mesh share it, and going back
        // to a robot that was shown before needs no mesh data from the sim (see `have` in the socket URL).
        const robot = msg.robot ?? "";
        const meshGeometry = (name: string | undefined) => {
          if (!name) return null;
          const key = `${robot}/${name}`;
          let made = MESH_CACHE.get(key) ?? null;
          const data = msg.meshes?.[name];
          if (!made && data?.vertices?.length && data.faces?.length) {
            made = new THREE.BufferGeometry();
            made.setAttribute("position", new THREE.BufferAttribute(new Float32Array(data.vertices), 3));
            made.setIndex(new THREE.BufferAttribute(data.vertices.length / 3 > 65535 ? new Uint32Array(data.faces) : new Uint16Array(data.faces), 1));
            made.computeVertexNormals();
            made.userData.cached = true;
            MESH_CACHE.set(key, made);
          }
          return made;
        };
        if (robot && msg.meshes && Object.keys(msg.meshes).length) MESHES_HELD.add(robot);
        for (const [name, geoms] of Object.entries(msg.bodies)) {
          const group = new THREE.Group();
          group.visible = name === "world";
          for (const g of geoms) {
            const [a, b, c] = g.size;
            let geometry: THREE.BufferGeometry | null;
            if (g.type === "box") geometry = new THREE.BoxGeometry(2 * a, 2 * b, 2 * c);
            else if (g.type === "sphere") geometry = new THREE.SphereGeometry(a, 24, 16);
            else if (g.type === "mesh") geometry = meshGeometry(g.mesh);
            else if (g.type === "cylinder" || g.type === "capsule") {
              geometry = g.type === "cylinder" ? new THREE.CylinderGeometry(a, a, 2 * b, 32) : new THREE.CapsuleGeometry(a, 2 * b, 8, 16);
              geometry.rotateX(Math.PI / 2); // three's cylinders run along y, MuJoCo's along z
            } else geometry = null;
            if (!geometry) continue; // a geom type this viewport does not know, or a mesh the manifest did not send
            const material = new THREE.MeshStandardMaterial({ color: new THREE.Color(g.rgba[0], g.rgba[1], g.rgba[2]), roughness: 0.6 });
            if (g.rgba[3] < 1) {
              material.transparent = true;
              material.opacity = g.rgba[3];
              material.depthWrite = false;
            }
            const mesh = new THREE.Mesh(geometry, material);
            mesh.position.set(...g.pos);
            mesh.quaternion.set(g.quat[1], g.quat[2], g.quat[3], g.quat[0]);
            mesh.castShadow = mesh.receiveShadow = true;
            mesh.userData.body = name;
            group.add(mesh);
          }
          w.station.add(group);
          w.bodies.set(name, { group, pos: null, quat: new THREE.Quaternion() });
        }
        setBrain(msg.mode === "live" ? msg : null);
        callbacks.current.onManifest(msg);
      } else if (msg.schema === "sim_state/v1") {
        for (const [name, pose] of Object.entries(msg.bodies)) {
          const b = w.bodies.get(name);
          if (!b) continue;
          const first = !b.pos;
          b.pos = new THREE.Vector3(...pose.pos);
          b.quat.set(pose.quat[1], pose.quat[2], pose.quat[3], pose.quat[0]);
          if (first) {
            b.group.position.copy(b.pos);
            b.group.quaternion.copy(b.quat);
            b.group.visible = true;
          }
        }
        const tp = msg.status?.protocol?.target_pos;
        w.marker.visible = !!tp;
        if (tp) {
          w.marker.position.set(tp[0], tp[1], tp[2] + 0.002);
          const c = msg.status.protocol!.kind === "tube" ? "#e8833a" : "#14a39a";
          for (const m of w.marker.children) ((m as THREE.Mesh).material as THREE.MeshBasicMaterial).color.set(c);
        }
        callbacks.current.onStatus({ ...msg.status, t: msg.t });
      }
    };
    ws.onclose = () => {
      if (socket.current === ws) callbacks.current.onDisconnect();
    };
    return () => {
      socket.current = null;
      setBrain(null);
      ws.close();
    };
  }, [session]);

  const label = brain && brainLabel(brain);
  return (
    <div className="relative h-full w-full">
      <div ref={mount} className="h-full w-full" />
      {label && (
        <span
          className={`pointer-events-none absolute left-3 top-3 rounded-[3px] bg-white/90 px-2 py-1 font-mono text-[10px] shadow-[0_0_0_1px_var(--color-line)] ${brain?.controller === "learned_policy_v1" ? "text-accent" : "text-neutral-500"}`}
          title={brain?.policy_note ?? undefined}
        >
          {label}
        </span>
      )}
    </div>
  );
});

export default LiveViewport;
