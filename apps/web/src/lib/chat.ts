import { useSim } from "@/lib/scene/store";

export async function sendChat(content: string) {
  const sim = useSim.getState();
  if (sim.busy || !content.trim()) return;
  sim.addMessage({ role: "user", content: content.trim() });
  sim.setBusy(true);
  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        messages: useSim.getState().messages.map(({ role, content }) => ({ role, content })),
        scene: sim.summary(),
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error ?? `Request failed (${res.status})`);
    const changes = useSim.getState().applyActions(data.actions ?? []);
    useSim.getState().addMessage({ role: "assistant", content: data.message, changes });
  } catch (err) {
    useSim.getState().addMessage({ role: "assistant", content: `Something went wrong: ${err instanceof Error ? err.message : err}` });
  } finally {
    useSim.getState().setBusy(false);
  }
}
