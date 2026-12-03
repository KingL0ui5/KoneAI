import { create } from "zustand";
import { api, ApiError, type Bundle, type SceneOp } from "@/lib/api";

type EnvState = {
  simId: string | null;
  bundle: Bundle | null;
  error: string | null;
  notice: string | null;
  /** Item ids with a Keenable lookup in flight. */
  looking: string[];
  selected: string | null;
  init: (simId: string, prompt?: string) => Promise<void>;
  reload: () => Promise<void>;
  ops: (ops: SceneOp[]) => Promise<void>;
  lookup: (itemId: string, refresh?: boolean) => Promise<void>;
  addAsset: (query: string, kind: "item" | "fixture") => Promise<void>;
  select: (instance: string | null) => void;
  clearMessages: () => void;
};

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export const useEnv = create<EnvState>((set, get) => {
  /** Lookups resolve out of order, so only ever move forward in revisions. */
  const accept = (b: Bundle) => set((s) => (!s.bundle || b.scene.revision >= s.bundle.scene.revision ? { bundle: b } : {}));

  return {
    simId: null,
    bundle: null,
    error: null,
    notice: null,
    looking: [],
    selected: null,

    init: async (simId, prompt) => {
      if (get().simId === simId) return;
      set({ simId, bundle: null, error: null });
      try {
        const b = await api<Bundle>("/api/scenes", { scene_id: simId, prompt: prompt ?? "" });
        set({ bundle: b });
        // The brief starts with labelled estimates; each lookup swaps in figures from a real page.
        b.scene.brief.items.filter((i) => i.lookup_status === "pending").forEach((i) => void get().lookup(i.item_id));
      } catch (e) {
        set({ error: message(e) });
      }
    },

    reload: async () => {
      try {
        set({ bundle: await api<Bundle>(`/api/scenes/${get().simId}`) });
      } catch (e) {
        set({ error: message(e) });
      }
    },

    ops: async (ops) => {
      const send = () => api<Bundle>(`/api/scenes/${get().simId}/ops`, { schema: "scene_op/v1", base_revision: get().bundle!.scene.revision, ops });
      try {
        set({ error: null });
        accept(
          await send().catch(async (e) => {
            if (!(e instanceof ApiError) || e.status !== 409) throw e;
            await get().reload();
            return send();
          }),
        );
      } catch (e) {
        set({ error: message(e) });
        await get().reload();
      }
    },

    lookup: async (itemId, refresh = false) => {
      set((s) => ({ looking: [...s.looking, itemId] }));
      try {
        accept(await api<Bundle>(`/api/scenes/${get().simId}/items/${itemId}/lookup${refresh ? "?refresh=true" : ""}`, {}));
      } catch (e) {
        set({ error: message(e) });
      } finally {
        set((s) => ({ looking: s.looking.filter((i) => i !== itemId) }));
      }
    },

    addAsset: async (query, kind) => {
      set({ error: null, notice: null });
      const b = await api<Bundle>(`/api/scenes/${get().simId}/assets`, { query, kind });
      accept(b);
      set({ notice: b.note ?? null });
    },

    select: (selected) => set({ selected }),
    clearMessages: () => set({ error: null, notice: null }),
  };
});
