import { create } from "zustand";
import type { SceneAction, SceneSummary } from "./actions";
import { ROBOT_TEMPLATES } from "./templates";
import type { ChatMessage, PaletteAsset, SceneObject, Vec3 } from "./types";

const uid = () => crypto.randomUUID().replace(/-/g, "").slice(0, 10);
const storageKey = (simId: string) => `kone:sim:${simId}`;

export function objectFromAsset(asset: PaletteAsset, position: Vec3): SceneObject {
  const base = { id: uid(), name: asset.name, color: asset.color, position, yaw: 0 };
  return asset.kind === "robot"
    ? { ...base, kind: "robot", template: asset.template, fixed: asset.template === "arm", root: ROBOT_TEMPLATES[asset.template].build() }
    : { ...base, kind: "prop", fixed: asset.fixed, root: { name: "root", geoms: structuredClone(asset.geoms) } };
}

function freeSpot(objects: SceneObject[]): Vec3 {
  for (let ring = 0; ring < 10; ring++) {
    const steps = Math.max(1, ring * 6);
    for (let i = 0; i < steps; i++) {
      const a = (i / steps) * Math.PI * 2;
      const p: Vec3 = [+(Math.cos(a) * ring * 1.5).toFixed(2), +(Math.sin(a) * ring * 1.5).toFixed(2), 0];
      if (objects.every((o) => Math.hypot(o.position[0] - p[0], o.position[1] - p[1]) > 1.2)) return p;
    }
  }
  return [0, 0, 0];
}

type SimState = {
  simId: string | null;
  objects: SceneObject[];
  selectedId: string | null;
  messages: ChatMessage[];
  generatedAssets: PaletteAsset[];
  busy: boolean;
  setBusy: (busy: boolean) => void;
  init: (simId: string) => void;
  addFromAsset: (asset: PaletteAsset, position?: Vec3) => string;
  updateObject: (id: string, patch: Partial<SceneObject>) => void;
  removeObject: (id: string) => void;
  select: (id: string | null) => void;
  applyActions: (actions: SceneAction[]) => number;
  addMessage: (m: Omit<ChatMessage, "id">) => void;
  addGeneratedAsset: (a: PaletteAsset) => void;
  summary: () => SceneSummary;
};

export const useSim = create<SimState>((set, get) => ({
  simId: null,
  objects: [],
  selectedId: null,
  messages: [],
  generatedAssets: [],
  busy: false,

  setBusy: (busy) => set({ busy }),

  init: (simId) => {
    const saved = localStorage.getItem(storageKey(simId));
    const data = saved ? JSON.parse(saved) : {};
    set({ simId, selectedId: null, objects: data.objects ?? [], messages: data.messages ?? [], generatedAssets: data.generatedAssets ?? [] });
  },

  addFromAsset: (asset, position) => {
    const obj = objectFromAsset(asset, position ?? freeSpot(get().objects));
    set((s) => ({ objects: [...s.objects, obj], selectedId: obj.id }));
    return obj.id;
  },

  updateObject: (id, patch) => set((s) => ({ objects: s.objects.map((o) => (o.id === id ? { ...o, ...patch } : o)) })),

  removeObject: (id) => set((s) => ({ objects: s.objects.filter((o) => o.id !== id), selectedId: s.selectedId === id ? null : s.selectedId })),

  select: (selectedId) => set({ selectedId }),

  applyActions: (actions) => {
    let objects = [...get().objects];
    let applied = 0;
    for (const a of actions) {
      const exists = "id" in a && objects.some((o) => o.id === a.id);
      switch (a.type) {
        case "add_robot": {
          const t = ROBOT_TEMPLATES[a.template];
          objects.push(objectFromAsset({ key: "", kind: "robot", template: a.template, name: a.name ?? t.label, color: a.color ?? "#ff4f2e", description: "" }, a.position ?? freeSpot(objects)));
          break;
        }
        case "add_prop":
          objects.push(objectFromAsset({ key: "", kind: "prop", name: a.name, geoms: a.geoms, fixed: a.fixed ?? false, color: a.color ?? "#94a3b8", description: "" }, a.position ?? freeSpot(objects)));
          break;
        case "move":
        case "rotate":
        case "set_color": {
          if (!exists) continue;
          const patch = a.type === "move" ? { position: a.position } : a.type === "rotate" ? { yaw: a.yaw } : { color: a.color };
          objects = objects.map((o) => (o.id === a.id ? { ...o, ...patch } : o));
          break;
        }
        case "remove":
          if (!exists) continue;
          objects = objects.filter((o) => o.id !== a.id);
          break;
        case "clear":
          objects = [];
          break;
      }
      applied++;
    }
    set((s) => ({ objects, selectedId: objects.some((o) => o.id === s.selectedId) ? s.selectedId : null }));
    return applied;
  },

  addMessage: (m) => set((s) => ({ messages: [...s.messages, { ...m, id: uid() }] })),

  addGeneratedAsset: (a) => set((s) => ({ generatedAssets: [a, ...s.generatedAssets] })),

  summary: () => get().objects.map(({ id, name, kind, template, position, yaw, color }) => ({ id, name, kind, template, position, yaw, color })),
}));

useSim.subscribe((s) => {
  if (!s.simId) return;
  localStorage.setItem(storageKey(s.simId), JSON.stringify({ objects: s.objects, messages: s.messages, generatedAssets: s.generatedAssets }));
});
