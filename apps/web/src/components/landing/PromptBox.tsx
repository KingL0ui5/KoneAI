import { useEffect, useState } from "react";

const EXAMPLES = [
  "We shelve shipping cartons, cable reels and boxes of A4 printer paper from inbound pallets in a 2,000 m² warehouse",
  "Our 800 m² stockroom receives 5 kg paint tins and plastic storage totes on pallets",
  "A 1,500 m² warehouse that puts away cases of bottled water and bags of cement",
];
const CHIPS = ["cartons, cable reels and printer paper", "paint tins and storage totes", "bottled water and cement bags"];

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
  const typed = useTypewriter(EXAMPLES, !prompt && !focused);

  const start = (text = prompt) => {
    if (!text.trim()) return;
    window.location.href = `/env/${crypto.randomUUID().slice(0, 8)}?prompt=${encodeURIComponent(text.trim())}`;
  };

  return (
    <div className="w-full max-w-[700px]">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          start();
        }}
        className="rounded-[6px] bg-white shadow-[0_0_0_1px_rgb(7_9_16/0.06),0_24px_48px_-24px_rgb(232_49_42/0.35)] transition-shadow focus-within:shadow-[0_0_0_1px_rgb(7_9_16/0.25),0_24px_48px_-24px_rgb(232_49_42/0.45)]"
      >
        <div className="label flex items-center justify-between border-b border-line px-4 py-2.5 text-[10px] text-neutral-400">
          <span className="flex items-center gap-2">
            <span className="h-1.5 w-1.5 rounded-full bg-accent" /> New warehouse
          </span>
          <span>MuJoCo · Keenable</span>
        </div>
        <textarea
          rows={2}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              start();
            }
          }}
          placeholder={focused ? "Describe your warehouse and what needs shelving…" : typed}
          className="block w-full resize-none bg-transparent px-4 pt-3 text-[17px] leading-relaxed text-ink outline-none placeholder:text-neutral-400"
        />
        <div className="flex items-center justify-between px-4 pb-3 pt-1">
          <span className="label text-[10px] text-neutral-400">↵ to simulate</span>
          <button
            type="submit"
            disabled={!prompt.trim()}
            className="label flex h-9 w-[150px] items-center justify-between rounded-[3px] bg-ink px-4 text-white transition-colors hover:bg-accent disabled:bg-neutral-300"
          >
            Simulate <span aria-hidden="true">→</span>
          </button>
        </div>
      </form>
      {showExamples && (
        <div className="mt-4 flex flex-wrap justify-center gap-1.5">
          {EXAMPLES.map((ex, i) => (
            <button
              key={ex}
              onClick={() => start(ex)}
              className="label rounded-[3px] bg-white/55 px-2.5 py-1.5 text-[10px] text-ink/70 backdrop-blur transition hover:bg-white hover:text-ink"
            >
              {CHIPS[i]} ↗
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
