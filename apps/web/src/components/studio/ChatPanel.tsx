import { useEffect, useRef, useState } from "react";
import type { ChatMessage } from "@/lib/api";

const SUGGESTIONS = ["Add 15 mL tubes, 1.7 cm across and 12 cm tall", "The plates weigh 80 g", "Remove the petri dishes"];

type Props = { messages: ChatMessage[]; busy: boolean; ready: boolean; model: string | null; onSend: (text: string) => void };

/**
 * The chat bar docked at the bottom of the environment view. Before anything is built it takes the first
 * description; after that every message edits the job and the environment is rebuilt.
 */
export default function ChatPanel({ messages, busy, ready, model, onSend }: Props) {
  const [input, setInput] = useState("");
  const [open, setOpen] = useState(false);
  const list = useRef<HTMLDivElement>(null);
  const shown = open ? messages : messages.slice(-2);

  useEffect(() => {
    list.current?.scrollTo({ top: list.current.scrollHeight, behavior: "smooth" });
  }, [messages.length, busy, open]);

  const send = (text = input) => {
    if (!text.trim() || busy) return;
    setInput("");
    onSend(text.trim());
  };

  return (
    <div className="w-full max-w-[720px]">
      {(shown.length > 0 || busy) && (
        <div ref={list} className="mb-2 max-h-[40vh] space-y-1.5 overflow-y-auto px-1">
          {messages.length > 2 && (
            <button onClick={() => setOpen(!open)} className="label mx-auto block rounded-[3px] bg-white/80 px-2 py-1 text-[9px] text-ink/50 backdrop-blur hover:text-ink">
              {open ? "Hide earlier messages" : `Show ${messages.length - 2} earlier`}
            </button>
          )}
          {shown.map((m, i) => (
            <div key={i} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
              <div className={`max-w-[85%] whitespace-pre-wrap rounded-[6px] px-3 py-2 text-sm shadow-[0_0_0_1px_rgb(12_33_38/0.06)] backdrop-blur ${m.role === "user" ? "bg-ink text-white" : "bg-white/95 text-ink"}`}>
                {m.content}
                {m.changed && <div className="label mt-1.5 text-[9px] text-accent">Environment rebuilt</div>}
              </div>
            </div>
          ))}
          {busy && (
            <div className="flex gap-1 px-2 py-2">
              {[0, 150, 300].map((d) => (
                <span key={d} className="h-1.5 w-1.5 animate-bounce rounded-full bg-accent" style={{ animationDelay: `${d}ms` }} />
              ))}
            </div>
          )}
        </div>
      )}

      {ready && !messages.length && (
        <div className="mb-2 flex flex-wrap justify-center gap-1.5">
          {SUGGESTIONS.map((s) => (
            <button key={s} onClick={() => send(s)} disabled={busy} className="label rounded-[3px] bg-white/80 px-2.5 py-1.5 text-[10px] text-ink/60 backdrop-blur transition hover:bg-white hover:text-ink disabled:opacity-40">
              {s}
            </button>
          ))}
        </div>
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
        className="flex items-center gap-2 rounded-[6px] bg-white p-2 pl-4 shadow-[0_0_0_1px_rgb(12_33_38/0.08),0_18px_40px_-18px_rgb(12_156_140/0.45)] focus-within:shadow-[0_0_0_1px_rgb(12_33_38/0.3),0_18px_40px_-18px_rgb(12_156_140/0.55)]"
      >
        <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={ready ? "Change anything: add or remove items, sizes, weights, the room…" : "Describe what the robot should move, with sizes"}
          className="h-9 min-w-0 flex-1 bg-transparent text-[15px] text-ink outline-none placeholder:text-neutral-400"
        />
        {ready && !model && <span className="label hidden text-[9px] text-neutral-400 sm:block">needs a Claude key</span>}
        <button disabled={busy || !input.trim()} className="label flex h-9 items-center gap-3 rounded-[3px] bg-ink px-3.5 text-[10px] text-white transition-colors hover:bg-accent disabled:bg-neutral-300">
          {ready ? "Update" : "Build"} <span aria-hidden="true">→</span>
        </button>
      </form>
    </div>
  );
}
