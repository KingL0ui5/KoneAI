import { create } from "zustand";
import { briefFromPrompt, checkItem, DEFAULT_ARM, type ArmParam, type ArmParams, type WarehouseBrief } from "./brief";

const storageKey = (simId: string) => `kone:env:${simId}`;

type EnvState = {
  simId: string | null;
  prompt: string;
  brief: WarehouseBrief;
  arm: ArmParams;
  /** Loads the saved environment, or builds a fresh brief when a new prompt arrives. */
  init: (simId: string, prompt?: string) => void;
  updateBrief: (patch: Partial<Pick<WarehouseBrief, "floor_area_m2" | "aisles">>) => void;
  setArm: (param: ArmParam, value: number) => void;
};

export const useEnv = create<EnvState>((set, get) => ({
  simId: null,
  prompt: "",
  brief: briefFromPrompt(""),
  arm: DEFAULT_ARM,

  init: (simId, prompt) => {
    const saved = localStorage.getItem(storageKey(simId));
    const data = saved ? JSON.parse(saved) : null;
    if (data && (!prompt || prompt === data.prompt)) return set({ simId, prompt: data.prompt, brief: data.brief, arm: data.arm });
    set({ simId, prompt: prompt ?? "", brief: briefFromPrompt(prompt ?? ""), arm: DEFAULT_ARM });
  },

  updateBrief: (patch) => set((s) => ({ brief: { ...s.brief, ...patch } })),

  setArm: (param, value) => {
    const arm = { ...get().arm, [param]: value };
    set((s) => ({ arm, brief: { ...s.brief, items: s.brief.items.map((i) => checkItem(i, arm)) } }));
  },
}));

useEnv.subscribe((s) => {
  if (!s.simId) return;
  localStorage.setItem(storageKey(s.simId), JSON.stringify({ prompt: s.prompt, brief: s.brief, arm: s.arm }));
});
