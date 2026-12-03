import { useEffect, useImperativeHandle, useRef, forwardRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { Pose, Scenery, Session } from "@/lib/api";
import type { SimEvent, SimManifest, SimState, SimStatus } from "@/lib/sim";

/** `layout` is where every loose object (items, carton) currently is, in MuJoCo coordinates. */
export type ViewportHandle = { send: (events: SimEvent[]) => void; layout: () => Record<string, Pose> };
type Props = {
  session: Session | null;
  scenery: Scenery | null;
  onStatus: (status: SimStatus & { t: number }) => void;
  onManifest: (manifest: SimManifest) => void;
  onDisconnect: () => void;
  onDrag?: () => void;
};
type BodyView = { group: THREE.Group; pos: THREE.Vector3 | null; quat: THREE.Quaternion };

/** MuJoCo point (z up) as a three.js world point (y up). */
const fromMujoco = (p: [number, number, number]) => new THREE.Vector3(p[0], p[2], -p[1]);
const DEFAULT_EYE = new THREE.Vector3(0.75, 1.45, 0.75);

/**
 * Draws the warehouse scenery and the packing station streamed from the sim server, and sends drags back.
 * Everything under `root` is in MuJoCo coordinates (z up); `root` is the only place that converts to three's y-up.
 */
const LiveViewport = forwardRef<ViewportHandle, Props>(function LiveViewport({ session, scenery, onStatus, onManifest, onDisconnect, onDrag }, ref) {
  const mount = useRef<HTMLDivElement>(null);
  const world = useRef<{
    camera: THREE.PerspectiveCamera;
    controls: OrbitControls;
    /** Where the camera settles for the current layout, and the layout it was chosen for. */
    home: THREE.Vector3;
    view: string;
    /** Height of the surface items rest on (MuJoCo z). */
    surfaceZ: number;
    scenery: THREE.Group;
    station: THREE.Group;
    bodies: Map<string, BodyView>;
    draggable: Set<string>;
    fly: { t: number; from: THREE.Vector3; to: THREE.Vector3 } | null;
  } | null>(null);
  const socket = useRef<WebSocket | null>(null);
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
  useImperativeHandle(ref, () => ({ send, layout }));

  useEffect(() => {
    const el = mount.current!;
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.shadowMap.enabled = true;
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    scene.background = new THREE.Color("#f4f4f1");
    scene.fog = new THREE.Fog("#f4f4f1", 40, 140);
    const camera = new THREE.PerspectiveCamera(45, 1, 0.02, 400);
    camera.position.set(0.75, 1.45, 0.75);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.set(0.1, 0.8, 0);
    controls.maxPolarAngle = Math.PI / 2 - 0.02;
    scene.add(new THREE.HemisphereLight("#ffffff", "#d9d6cc", 1.1));
    const sun = new THREE.DirectionalLight("#ffffff", 1.6);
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
    const w = { camera, controls, home: DEFAULT_EYE.clone(), view: "", surfaceZ: 0.75, scenery: sceneryGroup, station, bodies, draggable: new Set<string>(), fly: null as { t: number; from: THREE.Vector3; to: THREE.Vector3 } | null };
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
      send([{ type: "drag", body: drag.body, target_pos: [m.x, m.y, carton ? w.surfaceZ : Math.max(view.pos.z, w.surfaceZ + 0.06)] }]);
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
      if (w.fly) {
        w.fly.t = Math.min(w.fly.t + 0.01, 1);
        camera.position.lerpVectors(w.fly.from, w.fly.to, 1 - Math.pow(1 - w.fly.t, 3));
        if (w.fly.t >= 1) w.fly = null;
      }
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

  // Warehouse scenery: drawn only, never simulated. Then fly from above the floor into the packing station.
  useEffect(() => {
    const w = world.current;
    if (!w || !scenery) return;
    w.scenery.clear();
    const [fx, fy] = scenery.floor_size_m;
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(fx, fy), new THREE.MeshStandardMaterial({ color: "#e4e5df" }));
    floor.receiveShadow = true;
    w.scenery.add(floor);
    const wall = new THREE.MeshStandardMaterial({ color: "#d3d5cd" });
    for (const [x, y, sx, sy] of [[0, fy / 2, fx, 0.3], [0, -fy / 2, fx, 0.3], [fx / 2, 0, 0.3, fy], [-fx / 2, 0, 0.3, fy]]) {
      const m = new THREE.Mesh(new THREE.BoxGeometry(sx, sy, 6), wall);
      m.position.set(x, y, 3);
      w.scenery.add(m);
    }
    // Shelving fills the half of the floor beyond the packing station (x > 5 m), as instanced copies of one shelf.
    const rows = scenery.aisles * scenery.shelf_rows_per_aisle;
    const bays = Math.max(Math.floor((fx / 2 - 7) / 2.7), 1);
    const shelves = new THREE.InstancedMesh(new THREE.BoxGeometry(2.6, 1.0, 0.08), new THREE.MeshStandardMaterial({ color: "#5b6b8c" }), rows * bays * 4);
    const cartons = new THREE.InstancedMesh(new THREE.BoxGeometry(0.5, 0.5, 0.4), new THREE.MeshStandardMaterial({ color: "#c69a6a" }), rows * bays * 12);
    const m4 = new THREE.Matrix4();
    const pitch = (fy - 6) / Math.max(rows, 1);
    let i = 0;
    let j = 0;
    for (let r = 0; r < rows; r++)
      for (let b = 0; b < bays; b++)
        for (let level = 0; level < 4; level++) {
          const x = 5 + b * 2.7;
          const y = -fy / 2 + 3 + (r + 0.5) * pitch + (r % 2 ? -pitch * 0.3 : 0);
          shelves.setMatrixAt(i++, m4.makeTranslation(x, y, 0.3 + level * 1.3));
          for (let k = 0; k < 3; k++) if ((r * 7 + b * 3 + level + k) % 4) cartons.setMatrixAt(j++, m4.makeTranslation(x - 0.8 + k * 0.8, y, 0.55 + level * 1.3));
        }
    shelves.count = i;
    cartons.count = j;
    w.scenery.add(shelves, cartons);
    // Approach from the open side of the floor (x < 0) so the camera never passes through shelving.
    w.camera.position.set(-Math.min(fx * 0.3, 14), 12, Math.min(fy * 0.3, 14));
    w.fly = { t: 0, from: w.camera.position.clone(), to: w.home.clone() };
  }, [scenery]);

  // Live session: geometry once (sim_manifest/v1), then poses (sim_state/v1).
  useEffect(() => {
    if (!session) return;
    const ws = new WebSocket(`${session.wss_url}?token=${encodeURIComponent(session.token)}`);
    socket.current = ws;
    sessionId.current = session.session_id;
    // Robots drawn from meshes: the manifest names them, the vertex data is one binary buffer fetched once.
    const meshUrl = `${session.wss_url.replace(/^ws/, "http").replace(/\/ws\/.*$/, "")}/sessions/${session.session_id}/meshes?token=${encodeURIComponent(session.token)}`;
    let meshBuffer: Promise<ArrayBuffer> | null = null;
    const meshGeometry = new Map<string, THREE.BufferGeometry>();
    let latest = 0;
    ws.onmessage = async (ev) => {
      const msg = JSON.parse(ev.data) as SimManifest | SimState;
      if (msg.schema === "sim_manifest/v1") {
        const mine = ++latest;
        const buffer = msg.meshes ? await (meshBuffer ??= fetch(meshUrl).then((r) => r.arrayBuffer())) : null;
        const w = world.current;
        if (!w || mine !== latest || socket.current !== ws) return;
        w.station.clear();
        w.bodies.clear();
        w.draggable = new Set(msg.draggable);
        w.surfaceZ = msg.surface_z ?? 0.75;
        if (msg.view && JSON.stringify(msg.view) !== w.view) {
          // A different layout (for example the mobile picker's two benches): move the camera to frame it.
          w.view = JSON.stringify(msg.view);
          w.home = fromMujoco(msg.view.eye);
          w.controls.target.copy(fromMujoco(msg.view.target));
          w.fly = { t: w.fly?.t ?? 0, from: w.fly?.from ?? w.camera.position.clone(), to: w.home.clone() };
        }
        for (const [name, geoms] of Object.entries(msg.bodies)) {
          const group = new THREE.Group();
          group.visible = name === "world";
          for (const g of geoms) {
            const [a, b, c] = g.size;
            let geometry: THREE.BufferGeometry | undefined;
            if (g.type === "mesh") {
              const span = msg.meshes?.[g.mesh ?? ""];
              if (!span || !buffer) continue;
              geometry = meshGeometry.get(g.mesh!);
              if (!geometry) {
                geometry = new THREE.BufferGeometry();
                geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(buffer, span.vertices[0], span.vertices[1]), 3));
                geometry.setIndex(new THREE.BufferAttribute(new Uint32Array(buffer, span.faces[0], span.faces[1]), 1));
                geometry.computeVertexNormals();
                meshGeometry.set(g.mesh!, geometry);
              }
            } else if (g.type === "box") geometry = new THREE.BoxGeometry(2 * a, 2 * b, 2 * c);
            else if (g.type === "sphere") geometry = new THREE.SphereGeometry(a, 24, 16);
            else {
              geometry = g.type === "cylinder" ? new THREE.CylinderGeometry(a, a, 2 * b, 32) : new THREE.CapsuleGeometry(a, 2 * b, 8, 16);
              geometry.rotateX(Math.PI / 2); // three's cylinders run along y, MuJoCo's along z
            }
            const mesh = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color: new THREE.Color(g.rgba[0], g.rgba[1], g.rgba[2]), roughness: 0.6 }));
            mesh.position.set(...g.pos);
            mesh.quaternion.set(g.quat[1], g.quat[2], g.quat[3], g.quat[0]);
            mesh.castShadow = mesh.receiveShadow = true;
            mesh.userData.body = name;
            group.add(mesh);
          }
          w.station.add(group);
          w.bodies.set(name, { group, pos: null, quat: new THREE.Quaternion() });
        }
        callbacks.current.onManifest(msg);
      } else if (msg.schema === "sim_state/v1") {
        const w = world.current;
        if (!w) return;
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
        callbacks.current.onStatus({ ...msg.status, t: msg.t });
      }
    };
    ws.onclose = () => {
      if (socket.current === ws) callbacks.current.onDisconnect();
    };
    return () => {
      socket.current = null;
      ws.close();
      meshGeometry.forEach((g) => g.dispose());
    };
  }, [session]);

  return <div ref={mount} className="h-full w-full" />;
});

export default LiveViewport;
