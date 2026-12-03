/** Read a dropped paper in the browser. PDF text comes from pdf.js, which is loaded from a CDN on first use. */
const PDFJS = "https://cdn.jsdelivr.net/npm/pdfjs-dist@4.10.38/build";
const LIMIT = 28000; // the protocol reader takes 30,000 characters
const HINT = /q?PCR|[µμ]\s?l\b|\bul\b|primer|anneal|denatur|master mix|SYBR|TaqMan|cycles?\b/gi;

export const isPaper = (f: File) => /\.(pdf|txt|md)$/i.test(f.name) || f.type === "application/pdf" || f.type.startsWith("text/");

export type Paper = { title: string; text: string; pages: number; pages_kept: number };

/** The paper's text. A long paper is cut to its first page plus the pages that talk most about the PCR set-up. */
export async function paperText(file: File): Promise<Paper> {
  if (file.size > 25 * 1024 * 1024) throw new Error("That file is over 25 MB.");
  let pages: string[] = [];
  if (/\.pdf$/i.test(file.name) || file.type === "application/pdf") {
    const pdfjs = await import(/* @vite-ignore */ `${PDFJS}/pdf.min.mjs`);
    pdfjs.GlobalWorkerOptions.workerSrc = `${PDFJS}/pdf.worker.min.mjs`;
    const doc = await pdfjs.getDocument({ data: await file.arrayBuffer() }).promise;
    for (let i = 1; i <= Math.min(doc.numPages, 60); i++) {
      const content = await (await doc.getPage(i)).getTextContent();
      pages.push((content.items as { str?: string; hasEOL?: boolean }[]).map((it) => (it.str ?? "") + (it.hasEOL ? "\n" : " ")).join(""));
    }
  } else {
    pages = (await file.text()).match(/[\s\S]{1,4000}/g) ?? [];
  }
  const title = file.name.replace(/\.[a-z0-9]+$/i, "");
  const all = pages.join("\n\n").trim();
  if (all.length < 40) throw new Error("No text could be read from that file. A scanned paper has no text layer: paste the method instead.");
  if (all.length <= LIMIT) return { title, text: all, pages: pages.length, pages_kept: pages.length };
  const order = pages.map((p, i) => ({ i, score: i === 0 ? Infinity : (p.match(HINT) ?? []).length })).sort((a, b) => b.score - a.score);
  const keep = new Set<number>();
  let used = 0;
  for (const { i, score } of order) {
    const size = Math.min(pages[i].length, i === 0 ? 2000 : pages[i].length);
    if (score === 0 || used + size > LIMIT) continue;
    keep.add(i);
    used += size;
  }
  const text = [...keep].sort((a, b) => a - b).map((i) => (i === 0 ? pages[i].slice(0, 2000) : pages[i])).join("\n\n");
  return { title, text, pages: pages.length, pages_kept: keep.size };
}
