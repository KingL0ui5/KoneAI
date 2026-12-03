import { useCallback, useEffect, useState } from "react";
import { api, API_URL, clock, host, type Bom, type Job, type Orders } from "@/lib/api";
import { useEnv } from "@/lib/warehouse/store";
import { primaryButton, Spinner } from "./ui";

const gbp = (pence: number) => `£${(pence / 100).toFixed(2)}`;
const card = "rounded-[4px] bg-white p-5 shadow-[0_0_0_1px_rgb(7_9_16/0.06)]";

/** Stage 4: the parts list with sources, the test report, and the Creem checkout that unlocks the download. */
export default function PackStage() {
  const bundle = useEnv((s) => s.bundle)!;
  const id = bundle.scene.scene_id;
  const [orders, setOrders] = useState<Orders | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [bom, setBom] = useState<Bom | null>(null);
  const [busy, setBusy] = useState<"bom" | "pay" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);

  const refresh = useCallback(() => api<Orders>(`/api/scenes/${id}/orders`).then(setOrders), [id]);

  useEffect(() => {
    refresh().catch((e) => setError(e.message));
    api<{ done: Job | null }>(`/api/scenes/${id}/job`).then((r) => setJob(r.done), () => {});
  }, [id, refresh]);

  // Back from Creem: wait for the webhook (or the checkout status check) to mark the order paid.
  useEffect(() => {
    if (!new URLSearchParams(location.search).has("order") || orders?.robot_pack_paid) return;
    const t = setInterval(() => void refresh(), 2000);
    return () => clearInterval(t);
  }, [orders?.robot_pack_paid, refresh]);

  const run = async (kind: "bom" | "pay", fn: () => Promise<void>) => {
    setBusy(kind);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const checkout = () =>
    run("pay", async () => {
      const res = await api<{ order: { order_id: string }; checkout_url: string | null; creem_configured: boolean }>("/api/checkout", { scene_id: id, product: "robot_pack" });
      if (res.checkout_url) location.href = res.checkout_url;
      else setPending(res.order.order_id);
    });
  const simulate = () =>
    run("pay", async () => {
      await api("/api/dev/simulate-payment", { order_id: pending });
      setPending(null);
      await refresh();
    });

  const paid = orders?.robot_pack_paid ?? false;
  const passed = job?.report?.overall_pass ?? false;
  const product = orders?.products.robot_pack;
  const simulated = orders?.orders.some((o) => o.status === "paid" && o.payment.simulated);
  const headline = job?.report?.tests.filter((t) => t.metric === "items_shelved_rate") ?? [];

  return (
    <div className="flex-1 overflow-y-auto">
      <div className="mx-auto grid max-w-6xl grid-cols-[1fr_340px] gap-6 p-8">
        <div className="space-y-6">
          <div>
            <p className="label text-[10px] text-ink/45">Robot Pack</p>
            <h1 className="mt-2 text-3xl tracking-[-0.03em]">Everything from this simulation, in one download</h1>
          </div>

          <div className={card}>
            <div className="flex items-center justify-between">
              <h2 className="label text-[10px] text-ink/45">Simulation test report</h2>
              {job && <span className={`label text-[10px] ${passed ? "text-emerald-600" : "text-accent"}`}>{passed ? "Passed" : "Not passed"}</span>}
            </div>
            {job?.report ? (
              <>
                <div className="mt-4 grid grid-cols-2 gap-4">
                  {headline.map((t) => (
                    <div key={t.test_id}>
                      <p className="text-4xl tracking-[-0.04em]">{((t.value ?? 0) * 100).toFixed(0)}%</p>
                      <p className="mt-1 text-sm text-ink/60">
                        of items shelved, {t.test_id === "nominal" ? "undisturbed" : "while being shoved and knocked"} ({t.episodes} runs)
                      </p>
                    </div>
                  ))}
                </div>
                <p className="mt-4 text-[11px] text-ink/45">{job.report.method} {job.report.practice_episodes} runs in total. Not a safety certificate; nothing here has run on a real robot.</p>
              </>
            ) : (
              <p className="mt-3 text-sm text-ink/60">
                No practice run yet. <a href={`/env/${id}/train`} className="underline">Run practice</a> to produce the report.
              </p>
            )}
          </div>

          <div className={card}>
            <div className="flex items-center justify-between">
              <h2 className="label text-[10px] text-ink/45">Parts list, sourced by Keenable</h2>
              <button onClick={() => run("bom", async () => setBom(await api<Bom>(`/api/scenes/${id}/bom${bom ? "?refresh=true" : ""}`, {})))} disabled={busy === "bom"} className="rounded-[3px] bg-ink/[0.06] px-3 py-1.5 text-xs hover:bg-ink/[0.1]">
                {busy === "bom" ? <><Spinner /> Searching supplier pages…</> : bom ? "Search again" : "Find parts"}
              </button>
            </div>
            {bom ? (
              <>
                <table className="mt-4 w-full text-left text-sm">
                  <thead className="label text-[10px] text-ink/40">
                    <tr>
                      <th className="pb-2 font-normal">Part</th>
                      <th className="pb-2 font-normal">Qty</th>
                      <th className="pb-2 font-normal">Candidate found</th>
                      <th className="pb-2 text-right font-normal">Listed price</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bom.lines.map((l) => (
                      <tr key={l.line} className="border-t border-line align-top">
                        <td className="py-2 pr-3">{l.part}</td>
                        <td className="py-2 pr-3 font-mono text-xs">{l.qty}</td>
                        <td className="py-2 pr-3 text-xs text-ink/60">
                          {l.source_url ? (
                            <>
                              {l.candidate ?? l.supplier ?? "supplier page"}
                              <br />
                              <a href={l.source_url} target="_blank" rel="noreferrer" className="font-mono text-[11px] text-ink underline decoration-accent/60 underline-offset-2">
                                {host(l.source_url)}
                              </a>
                              {l.retrieved_at && <span className="font-mono text-[11px]">, found {clock(l.retrieved_at)}</span>}
                            </>
                          ) : (
                            <span className="text-ink/40">{l.note ?? "not sourced"}</span>
                          )}
                        </td>
                        <td className="py-2 text-right font-mono text-xs">{l.listed_price ? `${l.listed_price.amount} ${l.listed_price.currency}` : <span className="text-ink/35">not listed</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="mt-3 text-[11px] text-ink/45">{bom.note} Prices as of {clock(bom.built_at)}.</p>
              </>
            ) : (
              <p className="mt-3 text-sm text-ink/60">Keenable searches supplier pages for each part category of the arm and records the page and any listed price.</p>
            )}
          </div>
        </div>

        <aside className="space-y-4">
          <div className={`${card} thermal-panel !bg-[#0d0f16] text-white`}>
            <p className="label text-[10px] text-white/50">{product?.name ?? "Robot Pack"}</p>
            <p className="mt-3 text-5xl tracking-[-0.04em]">{product ? gbp(product.price_pence) : "…"}</p>
            <p className="mt-3 text-sm text-white/70">{product?.blurb}</p>
            <ul className="mt-4 space-y-1 font-mono text-[11px] text-white/60">
              {["robot.xml (MuJoCo model)", "planner_params.json", "validation_report.json", "brief.json with sources", "bom.json / bom.csv", "build_notes.md"].map((f) => (
                <li key={f}>· {f}</li>
              ))}
            </ul>
            <div className="mt-5 space-y-2">
              {paid ? (
                <a href={`${API_URL}/api/scenes/${id}/pack.zip`} className={`${primaryButton} !bg-accent`}>
                  Download the pack <span>↓</span>
                </a>
              ) : pending ? (
                <>
                  <p className="text-[11px] leading-relaxed text-white/70">
                    Creem isn't configured: the API key in <code>services/api/.env</code> is a placeholder, so no checkout was created. You can simulate the test payment to see the rest of the flow.
                  </p>
                  <button onClick={simulate} disabled={busy === "pay"} className={`${primaryButton} !bg-white !text-ink`}>
                    Simulate test payment <span>→</span>
                  </button>
                </>
              ) : (
                <button onClick={checkout} disabled={!passed || busy === "pay"} className={`${primaryButton} !bg-accent disabled:!bg-white/20`}>
                  {busy === "pay" ? "Opening checkout…" : "Pay with Creem"} <span>→</span>
                </button>
              )}
              {!passed && !paid && <p className="text-[11px] text-white/60">Sold only once practice runs pass the test suite.</p>}
              {paid && simulated && <p className="text-[11px] text-white/60">Unlocked by a simulated payment. No money moved and Creem was not called.</p>}
            </div>
            <p className="mt-4 text-[10px] text-white/40">Payments by Creem, test mode.</p>
          </div>
          {error && <p className="text-sm text-accent">{error}</p>}
          <p className="text-[11px] leading-relaxed text-ink/45">Not included: a neural policy file, a calibration wizard, or anything tested on hardware. The pack's README says the same.</p>
        </aside>
      </div>
    </div>
  );
}
