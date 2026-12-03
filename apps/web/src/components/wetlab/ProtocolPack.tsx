import { useEffect, useState } from "react";
import { accountId, API_URL, money, type Config } from "@/lib/api";
import { loadBundle, num, wetlab, type Bundle, type PackOrder, type PackQuote } from "@/lib/wetlab";

const FILES: [string, string][] = [
  ["protocol.json", "The protocol with the quote behind every number"],
  ["run_plan.csv", "Every transfer in order: volume, from, to, when to change the tip"],
  ["plate_map.csv", "What goes in each well of the 96-well plate"],
  ["SOURCES.md", "Every page that was read, with the time it was read"],
  ["receipt.json", "The payment and the fingerprint of what you bought"],
];
const orderKey = (id: string) => `kone.protocol_order.${id}`;

/**
 * The Protocol Pack on the studio's results page: the protocol this simulation was opened from, its price, the Creem
 * checkout and the paid download. Self-contained, so the studio only has to pass the protocol id.
 */
export default function ProtocolPack({ protocolId, config }: { protocolId: string; config: Config | null }) {
  const [bundle, setBundle] = useState<Bundle | null>(null);
  const [quote, setQuote] = useState<PackQuote | null>(null);
  const [order, setOrder] = useState<PackOrder | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Read during the first render: the studio clears the address bar's query when it starts.
  const [orderId] = useState(() => new URLSearchParams(window.location.search).get("order") ?? window.localStorage.getItem(orderKey(protocolId)));

  useEffect(() => {
    loadBundle(protocolId)
      .then(setBundle)
      .catch(() => setError("This protocol is not on the backend any more. Open it again from the protocol page."));
  }, [protocolId]);
  useEffect(() => {
    if (!orderId) return;
    window.localStorage.setItem(orderKey(protocolId), orderId);
    let tries = 0;
    let timer: ReturnType<typeof setTimeout>;
    const poll = () =>
      wetlab
        .order(orderId)
        .then((o) => {
          setOrder(o);
          if (o.status === "awaiting_payment" && tries++ < 30) timer = setTimeout(poll, 2000);
        })
        .catch(() => window.localStorage.removeItem(orderKey(protocolId)));
    poll();
    return () => clearTimeout(timer);
  }, [orderId, protocolId]);

  const buy = async () => {
    setBusy(true);
    setError(null);
    try {
      const q = await wetlab.quote(protocolId);
      setQuote(q);
      const c = await wetlab.checkout(q.quote_id, accountId());
      window.localStorage.setItem(orderKey(protocolId), c.order_id);
      window.location.href = c.checkout_url;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };

  const forget = () => {
    window.localStorage.removeItem(orderKey(protocolId));
    setOrder(null);
    setQuote(null);
  };

  const p = bundle?.protocol;
  const creem = config?.creem_mode ?? "off";
  const mode = { live: "live payment", test: "test mode", off: "simulated payment" }[creem];
  const listed = (config as (Config & { catalog?: Record<string, { price: number; currency: string }> }) | null)?.catalog?.protocol_pack;
  const price = quote ? money(quote.price_cents, quote.currency) : listed ? money(listed.price, listed.currency) : "";
  const paid = order?.status === "paid";
  const print = order?.evidence_sha256 ?? quote?.evidence_sha256;
  const light = "label inline-flex h-10 items-center gap-4 rounded-[3px] bg-white px-4 text-[11px] text-ink transition-colors hover:bg-aqua disabled:opacity-60";

  return (
    <section className="overflow-hidden rounded-[6px] bg-white shadow-[0_0_0_1px_rgb(12_33_38/0.06)]">
      <div className="lab-panel flex flex-wrap items-end justify-between gap-4 p-4 text-white">
        <div className="min-w-0">
          <div className="flex items-center gap-3">
            <span className="label text-[10px] text-aqua">Protocol Pack</span>
            <span className="label text-[9px] text-white/60">{mode}</span>
          </div>
          <h3 className="mt-2 text-[20px] leading-snug tracking-tight">{p?.title ?? "Your protocol"}</h3>
          <p className="mt-1.5 max-w-[460px] text-[12px] leading-relaxed text-white/70">The protocol you ran on the robot: every number with its quote, the pipetting plan and the plate map, in one download.</p>
        </div>
        <div className="flex items-center gap-4">
          <span className="text-[30px] leading-none tracking-tight tabular-nums">{price}</span>
          {paid && order?.download_url ? (
            <a href={API_URL + order.download_url} className={light}>
              Download the pack <span aria-hidden="true">↓</span>
            </a>
          ) : (
            <button onClick={buy} disabled={busy || !p} className={light}>
              {busy ? "Opening the checkout…" : "Buy the Protocol Pack"} <span aria-hidden="true">→</span>
            </button>
          )}
        </div>
      </div>
      <div className="p-4">
        {error && <p className="mb-3 rounded-[3px] bg-[#f7d4cf] px-3 py-2 text-[13px] text-[#7a1f14]">{error}</p>}
        {order && (
          <p className={`mb-3 rounded-[3px] px-3 py-2 text-[13px] ${paid ? "bg-mint text-ink" : "bg-paper text-ink/70"}`}>
            {paid ? "Paid. Your pack is ready to download." : "Waiting for the payment…"} <span className="font-mono text-[11px] text-neutral-500">order {order.order_id} · proof {order.payment.proof ?? "none yet"}</span>
            {paid && (
              <button onClick={forget} className="ml-3 text-[12px] text-ink/60 underline decoration-line underline-offset-2 hover:text-accent">
                Buy another
              </button>
            )}
          </p>
        )}
        {p && (
          <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {[
              [`${p.evidence.verified} of ${p.evidence.numbers_quoted}`, "numbers confirmed in the source"],
              [`${num(p.plan.reaction.total_volume_ul)} µL`, "per reaction"],
              [`${p.plan.dilution_series.points} points`, "standard curve"],
              [String(p.plan.totals.transfers), `transfers, ${p.plan.totals.wells} wells`],
            ].map(([v, k]) => (
              <div key={k} className="rounded-[4px] bg-paper px-3 py-2.5">
                <dd className="font-mono text-[17px] leading-none tracking-tight">{v}</dd>
                <dt className="mt-1.5 text-[11px] leading-snug text-neutral-500">{k}</dt>
              </div>
            ))}
          </dl>
        )}
        <table className="mt-3 w-full">
          <tbody>
            {FILES.map(([name, what]) => (
              <tr key={name}>
                <td className="w-[150px] border-t border-line py-1.5 pr-3 align-top font-mono text-[12px]">{name}</td>
                <td className="border-t border-line py-1.5 align-top text-[13px] text-ink/70">{what}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-3 text-[12px] leading-relaxed text-neutral-500">
          {creem === "off" && "No Creem key on the backend, so this payment is simulated. "}
          {creem === "test" && "Creem test mode: pay with card 4111 1111 1111 1111, any future date, any CVC. No money moves. "}
          {creem === "live" && "Creem is in LIVE mode: a real card will be charged. "}
          The protocol is fingerprinted when you buy; the fingerprint goes into the Creem checkout and the download is only built if it still matches. Nothing in the pack was run on a real robot or checked at the bench.
        </p>
        {print && <p className="mt-2 break-all font-mono text-[10px] text-neutral-400">sha256 {print.slice(0, 32)}…</p>}
        <p className="label mt-3 flex flex-wrap items-center justify-between gap-2 text-[9px] text-neutral-400">
          <span>Payments by Creem, merchant of record</span>
          <a href={`/protocol?id=${protocolId}`} className="text-ink/60 hover:text-accent">
            Open the protocol →
          </a>
        </p>
      </div>
    </section>
  );
}
