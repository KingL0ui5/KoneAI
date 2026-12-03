import { useEffect, useState } from "react";

const EXAMPLES = [
  "50 mL tubes (3 cm across, 11.5 cm tall) and 96-well plates (12.8×8.5×1.4 cm) from the rack into a transport box in a 40 m² lab",
  "petri dishes (9 cm across, 1.5 cm tall) and 15 mL tubes (1.7 cm across, 12 cm tall) from the bench into a tray in a 60 m² teaching lab",
  "96-well plates (12.8×8.5×1.4 cm) and reagent bottles (7 cm across, 14 cm tall) from the bench into a carrier in a 25 m² lab",
];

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
    window.location.href = `/studio/${crypto.randomUUID().slice(0, 8)}?prompt=${encodeURIComponent(text.trim())}`;
  };

  return (
    <div className="w-full max-w-[700px]">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          start();
        }}
        className="rounded-[6px] bg-white shadow-[0_0_0_1px_rgb(7_9_16/0.06),0_24px_48px_-24px_rgb(12_156_140/0.28)] transition-shadow focus-within:shadow-[0_0_0_1px_rgb(7_9_16/0.25),0_24px_48px_-24px_rgb(12_156_140/0.4)]"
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
          onChange={(e) => setPrompt(e.target.value)}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              start();
            }
          }}
          placeholder={focused ? "We move … (sizes in cm) from … into … in a … m² lab" : `We move ${typed}`}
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
