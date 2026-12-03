import type { ReactNode } from "react";
import { clock, host, type Sourced } from "@/lib/api";

export function Section({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="border-b border-line p-4">
      <div className="flex items-center justify-between">
        <h3 className="label text-[10px] text-ink/45">{title}</h3>
        {aside}
      </div>
      <div className="mt-3 space-y-2">{children}</div>
    </section>
  );
}

export function Row({ k, v }: { k: string; v: ReactNode }) {
  return (
    <div className="flex justify-between gap-3 text-sm">
      <span className="shrink-0 text-ink/55">{k}</span>
      <span className="truncate text-right font-mono text-[11px] text-ink/80">{v}</span>
    </div>
  );
}

/** "from anker.com, found 10:02" with a link to the page the figure came from. */
export function Source({ s }: { s: Sourced }) {
  if (!s.source_url) return null;
  return (
    <>
      from{" "}
      <a href={s.source_url} target="_blank" rel="noreferrer" title={s.source_title ?? s.source_url} className="text-ink underline decoration-accent/60 underline-offset-2 hover:text-accent">
        {host(s.source_url)}
      </a>
      {s.retrieved_at && <>, found {clock(s.retrieved_at)}</>}
    </>
  );
}

export const Spinner = () => <span className="inline-block h-2.5 w-2.5 animate-spin rounded-full border border-ink/20 border-t-accent align-middle" />;

export const primaryButton = "label flex h-10 w-full items-center justify-between rounded-[3px] bg-ink px-4 text-white transition-colors hover:bg-accent disabled:cursor-not-allowed disabled:bg-ink/30";
export const chip = (on: boolean) => `rounded-[3px] px-2 py-1 font-mono text-[11px] ${on ? "bg-ink text-white" : "bg-ink/[0.06] text-ink/70 hover:bg-ink/[0.1]"}`;
