import { useEffect, useRef, useState } from "react";
import type { ChatMessage } from "@/lib/api";

const SUGGESTIONS = ["We also pack USB chargers, 5 × 4 × 3 cm", "The cable reels weigh 300 g", "Remove the small boxes", "Our warehouse is 800 m²"];

type Props = { messages: ChatMessage[]; busy: boolean; enabled: boolean; model: string | null; onSend: (text: string) => void };

/** Follow-up chat: the customer changes the brief in plain words and the warehouse is rebuilt. */
export default function ChatPanel({ messages, busy, enabled, model, onSend }: Props) {
  const [input, setInput] = useState("");
  const list = useRef<HTMLDivElement>(null);

  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight, behavior: "smooth" });
  }, [messages.length, busy]);

  const send = (text = input) => {
    if (!text.trim() || busy || !enabled) return;
    setInput("");
    onSend(text.trim());
  };

  return (
    <aside className="flex h-full flex-col border-l border-black/10 bg-white">
      <div className="flex items-center justify-between border-b border-black/10 p-3">
        <h2 className="text-sm font-medium">Copilot</h2>
        <span className="text-[11px] text-neutral-500">{model ? "Claude edits your job for you" : "needs a Claude key"}</span>
      </div>

      <div ref={list} className="flex-1 space-y-3 overflow-y-auto p-3">
        {!messages.length && (
          <p className="text-xs text-neutral-500">
            {enabled ? "Tell the copilot what changed: new items, different sizes or weights, a bigger warehouse. Your robot is re-tested on the new job." : "Describe your job first, then refine it here."}
          </p>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
            <div className={`max-w-[85%] whitespace-pre-wrap rounded-2xl px-3 py-2 text-sm ${m.role === "user" ? "bg-neutral-900 text-white" : "bg-neutral-100 text-neutral-800"}`}>
              {m.content}
              {m.changed && <div className="mt-1.5 text-[11px] text-emerald-600">✓ job updated, warehouse rebuilt</div>}
            </div>
          </div>
        ))}
        {busy && (
          <div className="flex gap-1 px-2 py-3">
            {[0, 150, 300].map((d) => (
              <span key={d} className="h-1.5 w-1.5 animate-bounce rounded-full bg-neutral-500" style={{ animationDelay: `${d}ms` }} />
            ))}
          </div>
        )}
      </div>

      <div className="space-y-2 border-t border-black/10 p-3">
        <div className="flex flex-wrap gap-1.5">
          {SUGGESTIONS.map((s) => (
            <button key={s} onClick={() => send(s)} disabled={busy || !enabled} className="rounded-full border border-black/10 px-2 py-0.5 text-[11px] text-neutral-500 hover:border-accent/60 hover:text-neutral-900 disabled:opacity-40">
              {s}
            </button>
          ))}
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            send();
          }}
          className="flex items-end gap-2 rounded-xl border border-black/10 bg-neutral-50 p-2 focus-within:border-accent/60"
        >
          <textarea
            rows={2}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                send();
              }
            }}
            placeholder={enabled ? "Ask the copilot…" : "Describe your job first"}
            disabled={!enabled}
            className="flex-1 resize-none bg-transparent text-sm outline-none placeholder:text-neutral-500"
          />
          <button disabled={busy || !enabled || !input.trim()} className="rounded-lg bg-neutral-900 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-40">
            Send
          </button>
        </form>
      </div>
    </aside>
  );
}
