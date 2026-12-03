import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { ROBOTS, DEFAULT_ROBOT_ID, type Robot } from "@/lib/robots";

const surface = "rounded-[6px] bg-white/95 backdrop-blur shadow-[0_0_0_1px_rgb(12_33_38/0.08)]";
const MENAGERIE = "https://github.com/google-deepmind/mujoco_menagerie";

/** Robot image on a `bg-ice` box; the box stays when the image is missing. */
function Thumb({ src, className }: { src: string; className: string }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [src]);
  return (
    <span className={`block shrink-0 overflow-hidden bg-ice ${className}`}>
      {!failed && <img src={src} alt="" loading="lazy" draggable={false} onError={() => setFailed(true)} className="h-full w-full object-cover" />}
    </span>
  );
}

/**
 * Drop-down listing the robot arms that have a MuJoCo Menagerie model. Controlled: `value` is a robot id.
 * `available` is the ids the simulation can run: the others are listed after them and cannot be chosen.
 * `busy` shows a spinner in the button and keeps the list closed.
 * `suggested` is the arm picked for the job: it is listed first, tagged, with the reason under its description.
 * The button carries a "Suggested" tag while that arm is the selected one.
 */
export default function RobotPicker({ value, onChange, available, busy = false, suggested }: { value: string; onChange: (robot: Robot) => void; available?: string[]; busy?: boolean; suggested?: { id: string; reason: string } | null }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);

  const selected: Robot | undefined = ROBOTS.find((r) => r.id === value) ?? ROBOTS.find((r) => r.id === DEFAULT_ROBOT_ID) ?? ROBOTS[0];
  const can = (r: Robot) => !available || available.includes(r.id);
  const ordered = useMemo(() => {
    const list = available ? [...ROBOTS.filter((r) => available.includes(r.id)), ...ROBOTS.filter((r) => !available.includes(r.id))] : ROBOTS;
    const pick = suggested && list.find((r) => r.id === suggested.id);
    return pick ? [pick, ...list.filter((r) => r !== pick)] : list;
  }, [available, suggested?.id]);
  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? ordered.filter((r) => r.name.toLowerCase().includes(q) || r.maker.toLowerCase().includes(q)) : ordered;
  }, [query, ordered]);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setActive(Math.max(0, ordered.findIndex((r) => r.id === selected?.id)));
    input.current?.focus();
    const down = (e: PointerEvent) => { if (!root.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", down);
    return () => document.removeEventListener("pointerdown", down);
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (open) list.current?.children[active]?.scrollIntoView({ block: "nearest" });
  }, [open, active]);

  useEffect(() => {
    if (busy) setOpen(false);
  }, [busy]);

  const pick = (robot: Robot) => { if (!can(robot)) return; onChange(robot); setOpen(false); };
  const onKeyDown = (e: KeyboardEvent) => {
    if (!open) return;
    if (e.key === "Escape") { e.stopPropagation(); setOpen(false); root.current?.querySelector("button")?.focus(); return; }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const step = e.key === "ArrowDown" ? 1 : -1;
      setActive((i) => {
        let next = Math.min(i, shown.length - 1);
        for (let n = 0; n < shown.length; n++) {
          next = (next + step + shown.length) % shown.length;
          if (can(shown[next])) return next;
        }
        return i;
      });
    } else if (e.key === "Enter" && e.target === input.current) {
      e.preventDefault();
      const robot = shown[active];
      if (robot) pick(robot);
    }
  };

  if (!selected) return null;
  return (
    <div ref={root} className="relative inline-block" onKeyDown={onKeyDown}>
      <button type="button" aria-haspopup="listbox" aria-expanded={open} aria-busy={busy} disabled={busy} onClick={() => setOpen((o) => !o)}
        className={`flex h-9 items-center gap-2 pl-1 pr-2.5 text-left text-ink outline-none transition-colors hover:bg-white focus-visible:ring-1 focus-visible:ring-accent ${surface}`}>
        <Thumb src={selected.image} className="h-7 w-7 rounded-[4px]" />
        <span className="flex flex-col justify-center">
          <span className="label text-[9px] leading-none text-ink/45">Robot</span>
          <span className="mt-0.5 flex items-center gap-1.5">
            <span className="max-w-[160px] truncate text-[13px] leading-none">{selected.name}</span>
            {suggested?.id === selected.id && <span className="label rounded-[3px] bg-mint/50 px-1 py-0.5 text-[8px] leading-none text-accent">Suggested</span>}
          </span>
        </span>
        {busy ? (
          <span role="status" aria-label="Changing the robot" className="ml-1 h-3 w-3 shrink-0 animate-spin rounded-full border-[1.5px] border-ink/15 border-t-accent" />
        ) : (
          <svg viewBox="0 0 10 10" aria-hidden="true" className={`ml-1 h-2.5 w-2.5 fill-none stroke-ink/50 transition-transform ${open ? "rotate-180" : ""}`}>
            <path d="M2 3.5l3 3 3-3" strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        )}
      </button>

      {open && (
        <div className={`absolute left-0 top-full z-30 mt-1.5 flex max-h-[min(60vh,520px)] w-[340px] flex-col overflow-hidden ${surface}`}>
          <div className="border-b border-line p-2">
            <input ref={input} type="text" value={query} placeholder="Filter robots" aria-label="Filter robots" spellCheck={false} autoComplete="off"
              onChange={(e) => { setQuery(e.target.value); setActive(0); }}
              className="h-7 w-full rounded-[3px] border border-line bg-white px-2 text-[12px] text-ink outline-none placeholder:text-ink/35 focus:border-accent" />
          </div>
          <ul ref={list} role="listbox" aria-label="Robot arms" className="min-h-0 flex-1 overflow-y-auto">
            {shown.map((r, i) => {
              const on = r.id === selected.id;
              const usable = can(r);
              return (
                <li key={r.id} role="option" aria-selected={on} aria-disabled={!usable} onClick={() => pick(r)} onPointerMove={() => usable && setActive(i)}
                  className={`flex gap-2.5 border-l-2 py-2 pl-2 pr-3 ${usable ? "cursor-pointer" : "cursor-not-allowed opacity-45 grayscale"} ${on ? "border-accent bg-ice" : `border-transparent ${usable ? `hover:bg-paper ${i === active ? "bg-paper" : ""}` : ""}`}`}>
                  <Thumb src={r.image} className="h-12 w-16 rounded-[3px]" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-baseline gap-1.5">
                      <span className="truncate text-[13px] font-medium text-ink">{r.name}</span>
                      <span className="truncate text-[12px] text-ink/50">{r.maker}</span>
                    </div>
                    <div className="label mt-0.5 flex flex-wrap gap-x-2 text-[9px] text-ink/45">
                      <span>{r.dof} DoF</span>
                      <span>{r.license}</span>
                      {available ? (
                        <span className={usable ? "text-accent" : ""}>{usable ? "In simulation" : "Not in the simulation yet"}</span>
                      ) : (
                        <span className={r.in_sim ? "text-accent" : ""}>{r.in_sim ? "In simulation" : "Model available"}</span>
                      )}
                    </div>
                    <p className="mt-1 line-clamp-2 text-[12px] leading-snug text-ink/60">{r.description}</p>
                    {suggested?.id === r.id && (
                      <p className="mt-1.5 rounded-[3px] bg-mint/50 px-2 py-1 text-[11px] leading-snug text-ink/80">
                        <span className="label mr-1.5 text-[8px] text-accent">Suggested for your job</span>
                        {suggested.reason}
                      </p>
                    )}
                  </div>
                </li>
              );
            })}
            {!shown.length && <li role="presentation" className="px-3 py-4 text-[12px] text-ink/50">No robots match.</li>}
          </ul>
          <p className="border-t border-line px-3 py-2 text-[11px] text-ink/50">
            Models from <a href={MENAGERIE} target="_blank" rel="noopener" className="text-accent hover:underline">MuJoCo Menagerie</a>.
          </p>
        </div>
      )}
    </div>
  );
}
