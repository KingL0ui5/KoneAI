import type { APIRoute } from "astro";
import { GeneratedAsset } from "@/lib/scene/actions";
import { completeJson, llmConfigured } from "@/lib/llm/client";
import { mockAsset } from "@/lib/llm/mock";
import { assetSystemPrompt } from "@/lib/llm/prompts";

export const POST: APIRoute = async ({ request }) => {
  const prompt = String((await request.json().catch(() => ({})))?.prompt ?? "").trim();
  if (!prompt) return Response.json({ error: "Prompt is required" }, { status: 400 });

  if (!llmConfigured()) return Response.json(mockAsset(prompt));

  try {
    const asset = GeneratedAsset.safeParse(await completeJson(assetSystemPrompt, [{ role: "user", content: prompt }]));
    if (!asset.success) return Response.json({ error: "The model returned an invalid asset, try rephrasing." }, { status: 502 });
    return Response.json(asset.data);
  } catch (err) {
    return Response.json({ error: err instanceof Error ? err.message : "LLM error" }, { status: 502 });
  }
};
