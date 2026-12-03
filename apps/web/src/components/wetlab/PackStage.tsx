import { Button, Card } from "@/components/studio/Panels";
import { API_URL, money, type Config } from "@/lib/api";
import type { Bundle, Category, PackOrder, PackQuote } from "@/lib/wetlab";

const FILES: [string, string][] = [
  ["run_plan.csv", "Every transfer in order: volume, from, to, when to change the tip"],
  ["plate_map.csv", "What goes in each well of the 96-well plate"],
  ["protocol.json", "The protocol with the quote behind every number"],
  ["hardware_comparison.csv", "The shortlist side by side, confirmed figures marked"],
  ["SOURCES.md", "Every page that was read, with the time it was read"],
  ["receipt.json", "The payment and the fingerprint of what you bought"],
];

type Props = { bundle: Bundle; ready: Category[]; quote: PackQuote | null; order: PackOrder | null; config: Config | null; busy: boolean; onBuy: () => void; onHardware: () => void; onBack: () => void };

export default function PackStage({ bundle, ready, quote, order, config, busy, onBuy, onHardware, onBack }: Props) {
  const p = bundle.protocol;
  const creem = config?.creem_mode ?? "off";
  const mode = { live: "live payment", test: "test mode", off: "simulated payment" }[creem];
  const listed = (config as (Config & { catalog?: Record<string, { price: number; currency: string }> }) | null)?.catalog?.protocol_pack;
  const price = quote ? money(quote.price_cents, quote.currency) : listed ? money(listed.price, listed.currency) : "";
  const products = ready.reduce((n, c) => n + c.products.length, 0);
  const figures = ready.reduce((n, c) => n + c.evidence.verified, 0);
  const paid = order?.status === "paid";
  const print = order?.evidence_sha256 ?? quote?.evidence_sha256;
  return (
    <div className="flex-1">
      <div className="mx-auto grid max-w-[1080px] gap-6 p-6 md:grid-cols-[1fr_340px]">
        <header className="flex flex-wrap items-end justify-between gap-3 md:col-span-2">
          <div>
            <span className="label text-accent">Summary</span>
            <h2 className="mt-1 text-[24px] tracking-tight text-ink">Your protocol, checked and ready to run</h2>
          </div>
          <Button quiet onClick={onBack}>
            Back to the robot run
          </Button>
        </header>
        <div className="min-w-0 space-y-3">
          <Card tag="Protocol" title={p.title} aside={p.chemistry}>
            <dl className="mt-3 grid grid-cols-3 gap-2">
              {[
                [`${p.evidence.verified} of ${p.evidence.numbers_quoted}`, "protocol numbers confirmed"],
                [String(p.plan.totals.transfers), "transfers planned"],
                [products ? `${figures}` : "–", products ? `hardware figures confirmed, ${products} products` : "no hardware yet"],
              ].map(([v, k]) => (
                <div key={k} className="rounded-[4px] bg-paper px-3 py-2.5">
                  <dd className="font-mono text-[19px] leading-none tracking-tight">{v}</dd>
                  <dt className="mt-1.5 text-[11px] leading-snug text-neutral-500">{k}</dt>
                </div>
              ))}
            </dl>
          </Card>
          <Card tag="Protocol Pack" title="One download with everything behind this page">
            <table className="mt-2 w-full">
              <tbody>
                {FILES.map(([name, what]) => (
                  <tr key={name}>
                    <td className="w-[190px] border-t border-line py-1.5 pr-3 align-top font-mono text-[12px]">{name}</td>
                    <td className="border-t border-line py-1.5 align-top text-[13px] text-ink/70">{what}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-3 text-[12px] leading-relaxed text-neutral-500">Nothing in the pack has been run on a real robot or checked at the bench.</p>
          </Card>
          {order && (
            <Card tag="Order" title={paid ? "Paid. Your pack is ready." : "Waiting for the payment"} aside={order.order_id}>
              <p className="mt-2 font-mono text-[11px] text-neutral-500">payment proof: {order.payment.proof ?? "none yet"}</p>
              {paid && order.download_url && (
                <a href={API_URL + order.download_url} className="label mt-3 inline-flex h-9 items-center gap-4 rounded-[3px] bg-ink px-3.5 text-[10px] text-white transition-colors hover:bg-accent">
                  Download the Protocol Pack <span aria-hidden="true">↓</span>
                </a>
              )}
            </Card>
          )}
        </div>
        <aside className="self-start md:sticky md:top-16">
          <section className="overflow-hidden rounded-[6px] bg-white shadow-[0_0_0_1px_rgb(12_33_38/0.06)]">
            <div className="lab-panel p-4 text-white">
              <div className="flex items-center justify-between">
                <span className="label text-[10px] text-aqua">Protocol Pack</span>
                <span className="label text-[9px] text-white/60">{mode}</span>
              </div>
              <h3 className="mt-3 text-[30px] leading-none tracking-tight tabular-nums">{price}</h3>
              <p className="mt-3 text-[12px] leading-relaxed text-white/70">The pipetting plan, the plate map, the hardware shortlist and the source and quote behind every number.</p>
            </div>
            <div className="p-4">
              {paid ? (
                <p className="text-[13px] text-accent">Paid. The download is on the left.</p>
              ) : products === 0 ? (
                <>
                  <p className="text-[13px]">Shortlist the hardware first.</p>
                  <p className="mt-2 text-[12px] leading-relaxed text-neutral-500">The pack is only sold with figures that were found and checked on the makers' pages.</p>
                  <div className="mt-3 flex">
                    <Button quiet onClick={onHardware}>
                      Choose the hardware
                    </Button>
                  </div>
                </>
              ) : (
                <>
                  <div className="flex">
                    <Button onClick={onBuy} disabled={busy}>
                      {busy ? "Opening the checkout…" : "Buy the Protocol Pack"}
                    </Button>
                  </div>
                  <p className="mt-3 text-[12px] leading-relaxed text-neutral-500">
                    {creem === "off" && "No Creem key on the backend, so this payment is simulated."}
                    {creem === "test" && "Creem test mode: pay with card 4111 1111 1111 1111, any future date, any CVC. No money moves."}
                    {creem === "live" && "Creem is in LIVE mode: a real card will be charged."}
                  </p>
                </>
              )}
              <div className="mt-4 border-t border-line pt-3">
                <p className="text-[13px]">You get exactly what you saw</p>
                <p className="mt-2 text-[12px] leading-relaxed text-neutral-500">
                  The protocol and shortlist are fingerprinted when you buy. The fingerprint goes into the Creem checkout, and the download is only built if it still matches.
                </p>
                {print && <p className="mt-2 break-all font-mono text-[10px] text-neutral-400">sha256 {print.slice(0, 32)}…</p>}
              </div>
              <p className="label mt-3 text-[9px] text-neutral-400">Payments by Creem, merchant of record</p>
            </div>
          </section>
        </aside>
      </div>
    </div>
  );
}
