import { useEffect, useRef, useState } from "react";
import { isPaper, paperText } from "@/lib/paper";
import { wetlab } from "@/lib/wetlab";

const EXAMPLES = [
  "50 mL tubes (3 cm across, 11.5 cm tall) and 96-well plates (12.8×8.5×1.4 cm) from the rack into a transport box in a 40 m² lab",
  "petri dishes (9 cm across, 1.5 cm tall) and 15 mL tubes (1.7 cm across, 12 cm tall) from the bench into a tray in a 60 m² teaching lab",
  "96-well plates (12.8×8.5×1.4 cm) and reagent bottles (7 cm across, 14 cm tall) from the bench into a carrier in a 25 m² lab",
];
const WORKING = {
  paper: "Reading your paper in the browser",
  read: "Claude is recording every number with its quote, then code checks each quote against the source",
};

function useTypewriter(words: string[], active: boolean) {
  const [text, setText] = useState("");
  useEffect(() => {
    if (!active) return;
    let word = 0;
    let i = 0;
    let deleting = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = () => {
      const w = words[word];
      i += deleting ? -1 : 1;
      setText(w.slice(0, i));
      let delay = deleting ? 22 : 50;
      if (!deleting && i === w.length) [deleting, delay] = [true, 1800];
      else if (deleting && i === 0) [deleting, word, delay] = [false, (word + 1) % words.length, 300];
      timer = setTimeout(tick, delay);
    };
    timer = setTimeout(tick, 400);
    return () => clearTimeout(timer);
  }, [words, active]);
  return text;
}

export default function PromptBox({ showExamples = true }: { showExamples?: boolean }) {
  const [prompt, setPrompt] = useState("");
  const [focused, setFocused] = useState(false);
  const [paper, setPaper] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState<"paper" | "read" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);
  const typed = useTypewriter(EXAMPLES, !prompt && !focused && !paper);

  const attach = (f: File | undefined) => {
    if (!f || busy) return;
    if (!isPaper(f)) return setError("Drop a PDF or a text file.");
    setError(null);
    setPaper(f);
  };
  const readPaper = async (f: File) => {
    setBusy("paper");
    setError(null);
    try {
      const p = await paperText(f);
      setBusy("read");
      const bundle = await wetlab.read({ text: p.text, title: p.title });
      window.location.href = `/protocol?id=${bundle.protocol.protocol_id}`;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(null);
    }
  };
  const start = (text = prompt) => {
    if (busy) return;
    if (paper) return void readPaper(paper);
    if (!text.trim()) return;
    window.location.href = `/studio/${crypto.randomUUID().slice(0, 8)}?prompt=${encodeURIComponent(text.trim())}`;
  };

  return (
    <div className="w-full max-w-[700px]">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          start();
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          attach(e.dataTransfer.files[0]);
        }}
        className={`relative rounded-[6px] bg-white transition-shadow ${dragging ? "shadow-[0_0_0_2px_var(--color-accent),0_24px_48px_-24px_rgb(12_156_140/0.4)]" : "shadow-[0_0_0_1px_rgb(7_9_16/0.06),0_24px_48px_-24px_rgb(12_156_140/0.28)] focus-within:shadow-[0_0_0_1px_rgb(7_9_16/0.25),0_24px_48px_-24px_rgb(12_156_140/0.4)]"}`}
      >
        <div className="label flex items-center justify-between border-b border-line px-4 py-2.5 text-[10px] text-neutral-400">
          <span className="flex items-center gap-2">
            <span className="h-1.5 w-1.5 rounded-full bg-accent" /> Your bench task
          </span>
          <span>MuJoCo · Claude</span>
        </div>
        <textarea
          rows={2}
          value={prompt}
          disabled={busy !== null}
          onChange={(e) => setPrompt(e.target.value)}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              start();
            }
          }}
          placeholder={paper ? "Paper attached. Press ↵ to read it." : focused ? "We move … (sizes in cm) from … into … in a … m² lab" : `We move ${typed}`}
          className="block w-full resize-none bg-transparent px-4 pt-3 text-[17px] leading-relaxed text-ink outline-none placeholder:text-neutral-400"
        />
        <div className="flex items-center justify-between px-4 pb-3 pt-1">
          <span className="label flex min-w-0 items-center gap-3 text-[10px] text-neutral-400">
            <span className="shrink-0">{paper ? "↵ to read the paper" : "↵ to simulate"}</span>
            {paper ? (
              <span className="flex min-w-0 items-center gap-2 rounded-[3px] bg-mint px-2 py-1 text-ink/80">
                <span className="max-w-[220px] truncate" title={paper.name}>{paper.name}</span>
                <button type="button" disabled={busy !== null} onClick={() => { setPaper(null); setError(null); }} aria-label="Remove the paper" className="text-ink/50 hover:text-accent disabled:hover:text-ink/50">
                  ×
                </button>
              </span>
            ) : (
              <button type="button" onClick={() => file.current?.click()} className="uppercase tracking-[0.12em] text-ink/60 underline decoration-line underline-offset-4 hover:text-accent">
                or attach a paper (PDF)
              </button>
            )}
            <input ref={file} type="file" accept=".pdf,.txt,.md,application/pdf,text/plain" className="hidden" onChange={(e) => { attach(e.target.files?.[0]); e.target.value = ""; }} />
          </span>
          <button
            type="submit"
            disabled={busy !== null || (!paper && !prompt.trim())}
            className="label ml-3 flex h-9 w-[150px] shrink-0 items-center justify-between rounded-[3px] bg-ink px-4 text-white transition-colors hover:bg-accent disabled:bg-neutral-300"
          >
            {busy ? "Working…" : paper ? "Read paper" : "Simulate"} <span aria-hidden="true">→</span>
          </button>
        </div>
        {dragging && <div className="pointer-events-none absolute inset-0 flex items-center justify-center rounded-[6px] bg-mint/85 text-[17px] text-ink">Drop the paper to read it</div>}
      </form>
      {busy && (
        <p className="mt-5 flex items-center justify-center gap-3 text-center text-[14px] text-ink/70">
          <span className="h-2 w-2 shrink-0 animate-pulse rounded-full bg-accent" /> {WORKING[busy]}…
        </p>
      )}
      {error && <p className="mt-4 rounded-[3px] bg-[#f7d4cf] px-3 py-2 text-[13px] text-[#7a1f14]">{error}</p>}
      {showExamples && !busy && (
        <div className="mt-10 flex flex-wrap justify-center gap-1.5">
          <p className="mb-2.5 flex w-full items-center gap-4 text-[17px] font-medium tracking-tight text-ink">
            <span className="h-px flex-1 bg-ink/15" />
            <span>
              Give it a try <span className="text-accent">↓</span>
            </span>
            <span className="h-px flex-1 bg-ink/15" />
          </p>
          {EXAMPLES.map((ex) => (
            <button
              key={ex}
              onClick={() => start(`We move ${ex}.`)}
              className="label rounded-[3px] bg-white/55 px-2.5 py-1.5 text-[10px] text-ink/70 backdrop-blur transition hover:bg-white hover:text-ink"
            >
              {ex.split(" from the")[0]} ↗
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
