import type { APIRoute } from "astro";
import { z } from "zod";
import { parseActions } from "@/lib/scene/actions";
import { completeJson, llmConfigured } from "@/lib/llm/client";
import { mockChat } from "@/lib/llm/mock";
import { sceneSystemPrompt } from "@/lib/llm/prompts";

const Body = z.object({
  messages: z.array(z.object({ role: z.enum(["user", "assistant"]), content: z.string() })).min(1),
  scene: z.array(z.any()).default([]),
});

export const POST: APIRoute = async ({ request }) => {
  const parsed = Body.safeParse(await request.json().catch(() => null));
  if (!parsed.success) return Response.json({ error: "Invalid request" }, { status: 400 });
  const { messages, scene } = parsed.data;

  if (!llmConfigured()) return Response.json(mockChat(messages.at(-1)!.content, scene));

  try {
    const out = (await completeJson(sceneSystemPrompt(scene), messages.slice(-12))) as { message?: unknown; actions?: unknown };
    return Response.json({ message: typeof out.message === "string" ? out.message : "Done.", actions: parseActions(out.actions) });
  } catch (err) {
    return Response.json({ error: err instanceof Error ? err.message : "LLM error" }, { status: 502 });
  }
};
