type Msg = { role: "user" | "assistant"; content: string };

const env = (key: string): string | undefined => process.env[key] ?? (import.meta.env[key] as string | undefined);

export const llmConfigured = () => Boolean(env("LLM_API_KEY"));

export async function completeJson(system: string, messages: Msg[]): Promise<unknown> {
  const res = await fetch(`${env("LLM_BASE_URL") ?? "https://openrouter.ai/api/v1"}/chat/completions`, {
    method: "POST",
    headers: { Authorization: `Bearer ${env("LLM_API_KEY")}`, "Content-Type": "application/json" },
    body: JSON.stringify({
      model: env("LLM_MODEL") ?? "openai/gpt-4o-mini",
      messages: [{ role: "system", content: system }, ...messages],
      response_format: { type: "json_object" },
      temperature: 0.4,
    }),
  });
  if (!res.ok) throw new Error(`LLM request failed (${res.status}): ${(await res.text()).slice(0, 300)}`);
  const data = await res.json();
  const text: string = data.choices?.[0]?.message?.content ?? "";
  return JSON.parse(text.replace(/^\s*```(?:json)?|```\s*$/g, ""));
}
