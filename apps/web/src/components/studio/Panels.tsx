import type { ReactNode } from "react";
import { money, when, words, type Bom, type Brief, type Credits, type Config, type Job, type Quote, type Report, type RobotCard, type ServoSpec } from "@/lib/api";

export const Card = ({ tag, title, aside, children }: { tag: string; title: ReactNode; aside?: ReactNode; children?: ReactNode }) => (
  <section className="rounded-[6px] bg-white p-4 shadow-[0_0_0_1px_rgb(12_33_38/0.06)]">
    <div className="flex items-center justify-between">
      <span className="label text-[10px] text-accent">{tag}</span>
      {aside && <span className="label text-[9px] text-neutral-400">{aside}</span>}
    </div>
    <h3 className="mt-1 text-[16px] tracking-tight text-ink">{title}</h3>
    {children}
  </section>
);

export const Button = ({ children, onClick, disabled, quiet }: { children: ReactNode; onClick?: () => void; disabled?: boolean; quiet?: boolean }) => (
  <button
    onClick={onClick}
    disabled={disabled}
    className={`label flex h-9 items-center justify-between gap-4 rounded-[3px] px-3.5 text-[10px] transition-colors disabled:opacity-40 ${quiet ? "bg-ink/[0.06] text-ink hover:bg-ink hover:text-white" : "bg-ink text-white hover:bg-accent"}`}
  >
    {children} <span aria-hidden="true">→</span>
  </button>
);

const Note = ({ children }: { children: ReactNode }) => <p className="mt-2 text-[12px] leading-relaxed text-neutral-500">{children}</p>;
const th = "label py-1.5 text-left text-[9px] font-normal text-neutral-400";
const td = "border-t border-line py-1.5 pr-2 align-top text-[13px]";
const Link = ({ href, children }: { href: string; children: ReactNode }) => (
  <a href={href} target="_blank" rel="noopener" className="underline decoration-line underline-offset-2 hover:text-accent">
    {children}
  </a>
);
const host = (url: string) => new URL(url).hostname.replace(/^www\./, "");

export function BriefCard({ brief, built, busy, onBuild }: { brief: Brief; built: boolean; busy: boolean; onBuild: () => void }) {
  return (
    <Card tag="Your job" title="Here is what we understood" aside={brief.source.startsWith("claude") ? "read by Claude" : "read by rules"}>
      <p className="mt-1 text-[13px] text-neutral-500">
        {brief.floor_area_m2.toLocaleString()} m² floor · {brief.aisles} aisles · pick from a tote, pack into a shipping carton
      </p>
      <table className="mt-2 w-full">
        <thead>
          <tr>
            <th className={th}>Item</th>
            <th className={th}>Size</th>
            <th className={th}>Weight</th>
          </tr>
        </thead>
        <tbody>
          {brief.items.map((i) => (
            <tr key={i.item_id} className={i.accepted ? "" : "text-neutral-400"}>
              <td className={td}>
                {words(i.item_id)}
                {!i.accepted && <div className="text-[12px] text-accent">left out: {i.reject_reason}</div>}
              </td>
              <td className={td}>
                {i.size_m.map((x) => +(x * 100).toFixed(1)).join(" × ")} cm{i.shape === "cylinder" ? ", round" : ""}
              </td>
              <td className={td}>
                {Math.round(i.mass_kg * 1000)} g{i.mass_estimated && <span className="text-neutral-400"> est.</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!!brief.assumptions.length && <Note>We assumed: {brief.assumptions.join(" ")}</Note>}
      <div className="mt-3">
        <Button onClick={onBuild} disabled={busy || !brief.items.some((i) => i.accepted)}>
          {built ? "Rebuild my warehouse" : "Build my warehouse"}
        </Button>
      </div>
    </Card>
  );
}

const ROLE_TAG = { table_arm: "", mobile_picker: " (mobile, proof of concept)", view_only: " (view only)" };

/** The robot in the scene and the menu to switch it. Choosing another robot rebuilds the warehouse around it. */
export function RobotCardView({ card, busy, onChoose }: { card: RobotCard; busy: boolean; onChoose: (assetId: string) => void }) {
  return (
    <Card tag="Your robot" title={card.params ? "Standard motors, custom arm lengths" : card.name}>
      <select
        value={card.asset_id}
        disabled={busy}
        onChange={(e) => onChoose(e.target.value)}
        className="mt-2 block w-full rounded-[4px] border border-line bg-paper px-2 py-1.5 text-[13px] outline-none focus:border-ink/40"
      >
        {card.robots.map((r) => (
          <option key={r.asset_id} value={r.asset_id} disabled={!r.available}>
            {r.name}
            {r.available ? ROLE_TAG[r.role] : " (model not installed)"}
          </option>
        ))}
      </select>
      {card.params ? (
        <>
          <p className="mt-2 text-[13px]">
            Upper arm {Math.round(card.params.upper_arm_length * 100)} cm · forearm {Math.round(card.params.forearm_length * 100)} cm · reach {Math.round((card.reach_m ?? 0) * 100)} cm
          </p>
          <Note>Chosen from three preset lengths per link: {card.reason}. Six identical servos, one camera, one controller, the same for every customer.</Note>
        </>
      ) : (
        <Note>{card.note} Item size and weight limits are still the SO-101 arm's.</Note>
      )}
    </Card>
  );
}

export function ReportCard({ report }: { report: Report | null }) {
  if (!report)
    return (
      <Card tag="Proof" title="Testing your robot…">
        <Note>Hundreds of practice runs on your items, including heavier parts, a shifted carton and someone interfering. Free, before you pay anything.</Note>
      </Card>
    );
  if (report.error)
    return (
      <Card tag="Proof" title="The tests could not run">
        <Note>{report.error}</Note>
      </Card>
    );
  const rates = report.tests.filter((t) => t.metric === "success_rate");
  return (
    <Card tag="Proof" title={report.overall_pass ? "Test report: passed" : "Test report: not passed"} aside={`${report.episodes_per_test} runs per test`}>
      {rates.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-x-8 gap-y-3">
          {rates.map((t) => (
            <div key={t.test_id}>
              <div className={`text-[30px] leading-none tracking-tight tabular-nums ${t.pass ? "text-ink" : "text-accent"}`}>{Math.round(t.value * 100)}%</div>
              <div className="label mt-1.5 text-[9px] text-neutral-400">{words(t.test_id)}</div>
            </div>
          ))}
        </div>
      )}
      <table className="mt-3 w-full">
        <thead>
          <tr>
            <th className={th}>Test</th>
            <th className={th}>Result</th>
            <th className={th}>Needed</th>
          </tr>
        </thead>
        <tbody>
          {report.tests.map((t) => (
            <tr key={t.test_id}>
              <td className={td}>{words(t.test_id)}</td>
              <td className={`${td} ${t.pass ? "text-ink" : "text-accent"}`}>{t.metric === "success_rate" ? `${Math.round(t.value * 100)}%` : t.value}</td>
              <td className={`${td} text-neutral-400`}>{t.metric === "success_rate" ? `${Math.round(t.threshold * 100)}%` : t.threshold}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <Note>A simulation test report, not a safety certificate. Tested with the motion planner and assisted grasping.</Note>
    </Card>
  );
}

export function SpecCard({ spec }: { spec: ServoSpec }) {
  if (!spec.readings?.length) return null;
  return (
    <Card tag="Motor check" title={`Simulated with a ${spec.model_stall_torque_nm} N·m servo`} aside="read by Keenable">
      <table className="mt-2 w-full">
        <tbody>
          {spec.readings.map((r) => (
            <tr key={r.source_url}>
              <td className={td}>
                {r.stall_torque_kg_cm} kg·cm = {r.stall_torque_nm} N·m at {r.stall_torque_voltage_v ?? "?"} V
              </td>
              <td className={td}>
                <Link href={r.source_url}>{host(r.source_url)}</Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <Note>
        {spec.note} Read {when(spec.readings[0].retrieved_at)}.
      </Note>
    </Card>
  );
}

const CONFIDENCE = { listed: "shop price", reseller: "marketplace price", estimate: "our estimate" };

export function BomCard({ bom }: { bom: Bom | null }) {
  if (!bom)
    return (
      <Card tag="Parts" title="Finding parts and prices…">
        <Note>Keenable is reading supplier pages for current prices.</Note>
      </Card>
    );
  if (!bom.lines.length)
    return (
      <Card tag="Parts" title="No parts list for this robot">
        <Note>{bom.notes.join(" ")}</Note>
      </Card>
    );
  return (
    <Card tag="Parts" title="Parts list" aside={`via ${bom.search_provider}`}>
      <table className="mt-2 w-full">
        <thead>
          <tr>
            <th className={th}>Part</th>
            <th className={th}>Each</th>
            <th className={th}>Source</th>
          </tr>
        </thead>
        <tbody>
          {bom.lines.map((l) => (
            <tr key={l.line}>
              <td className={td}>
                {l.qty} × {l.part}
              </td>
              <td className={td}>
                {l.unit_price_cents == null ? <span className="text-accent">no price found</span> : money(l.unit_price_cents)}
                <div className="text-[11px] text-neutral-400">
                  {CONFIDENCE[l.price_confidence]}
                  {l.listed_price && l.listed_price.currency !== "EUR" ? `, listed ${l.listed_price.amount} ${l.listed_price.currency}` : ""}
                </div>
              </td>
              <td className={td}>
                {l.source_url ? <Link href={l.source_url}>{l.supplier}</Link> : <span className="text-neutral-400">{l.supplier}</span>}
                {!!l.other_prices?.length && (
                  <div className="text-[11px] text-neutral-400">
                    also{" "}
                    {l.other_prices.slice(0, 2).map((o, i) => (
                      <span key={o.source_url}>
                        {i > 0 && ", "}
                        <Link href={o.source_url}>{o.supplier}</Link> {o.unit_price} {o.currency}
                      </span>
                    ))}
                  </div>
                )}
              </td>
            </tr>
          ))}
          <tr>
            <td className={`${td} font-medium`}>Parts total{bom.total_is_complete ? "" : " (at least)"}</td>
            <td className={`${td} font-medium`} colSpan={2}>
              {money(bom.total_cents)}
            </td>
          </tr>
        </tbody>
      </table>
      <Note>
        Prices as of {when(bom.prices_as_of)}, converted with the {bom.fx.source_url ? <Link href={bom.fx.source_url}>ECB reference rates</Link> : "ECB reference rates"}. {bom.notes.join(" ")}
      </Note>
    </Card>
  );
}

type CheckoutProps = { quote: Quote; credits: Credits; config: Config; bom: Bom | null; busy: boolean; onBuy: () => void; onBuyCredits: () => void; onUseCredit: () => void };

export function CheckoutCard({ quote, credits, config, bom, busy, onBuy, onBuyCredits, onUseCredit }: CheckoutProps) {
  const mode = { live: "live payment", test: "test mode", off: "simulated payment" }[config.creem_mode];
  return (
<<<<<<< HEAD
    <Card tag="Robot Pack" title={`Robot Pack · ${money(quote.price_cents, quote.currency)}`} aside={mode}>
      <Note>
        The parts list with sources, build steps, your robot's model and this test report.
        {bom && bom.lines.length > 0 && ` With parts, about ${money(bom.total_cents + quote.price_cents)} to get started.`}
      </Note>
      <div className="mt-3 flex flex-wrap gap-2">
        {quote.validation_pass ? (
          <Button onClick={onBuy} disabled={busy}>
            Buy the Robot Pack
          </Button>
        ) : (
          <p className="text-[13px] text-accent">Not for sale: {quote.not_for_sale_reason ?? "this layout has not passed its tests."}</p>
        )}
=======
    <section className="overflow-hidden rounded-[6px] bg-white shadow-[0_0_0_1px_rgb(12_33_38/0.06)]">
      <div className="lab-panel p-4 text-white">
        <div className="flex items-center justify-between">
          <span className="label text-[10px] text-aqua">Robot Pack</span>
          <span className="label text-[9px] text-white/60">{mode}</span>
        </div>
        <h3 className="mt-3 text-[30px] leading-none tracking-tight tabular-nums">{money(quote.price_cents, quote.currency)}</h3>
        <p className="mt-3 text-[12px] leading-relaxed text-white/70">
          The parts list with sources, build steps, your robot's model and this test report.
          {bom && ` With parts, about ${money(bom.total_cents + quote.price_cents)} to get started.`}
        </p>
>>>>>>> c1c92949adb08cd4727682f9d220ca9afbb0e3c6
      </div>
      <div className="p-4">
        <div className="flex flex-wrap gap-2">
          {quote.validation_pass ? (
            <Button onClick={onBuy} disabled={busy}>
              Buy the Robot Pack
            </Button>
          ) : (
            <p className="text-[13px] text-accent">Not for sale: this layout has not passed its tests.</p>
          )}
        </div>
        <div className="mt-4 border-t border-line pt-3">
          <p className="text-[13px]">Changed your items or layout later?</p>
          <Note>
            You have {credits.credits} layout-change credit{credits.credits === 1 ? "" : "s"}. One credit re-tests a changed layout and issues an updated pack.
          </Note>
          <div className="mt-2 flex flex-wrap gap-2">
            {credits.credits > 0 && quote.validation_pass && (
              <Button quiet onClick={onUseCredit} disabled={busy}>
                Use 1 credit for this layout
              </Button>
            )}
            {config.creem_mode !== "off" && (
              <Button quiet onClick={onBuyCredits} disabled={busy}>
                {credits.pack.credits} credits · {money(credits.pack.price, credits.pack.currency)}
              </Button>
            )}
          </div>
        </div>
        <p className="label mt-3 text-[9px] text-neutral-400">Payments by Creem, merchant of record</p>
      </div>
    </section>
  );
}

export function JobCard({ job, downloadBase }: { job: Job; downloadBase: string }) {
  const paid = job.payment.status === "paid" ? (job.payment.method === "credit" ? "paid with 1 credit" : job.payment.method === "dev_simulated" ? "simulated payment" : "payment confirmed by Creem") : "waiting for payment";
  return (
    <Card tag="Order" title={`${job.job_id} · ${words(job.status)}`} aside={paid}>
      {job.error && <p className="mt-1 text-[13px] text-accent">{job.error}</p>}
      {job.download_url && (
        <a href={downloadBase + job.download_url} className="mt-3 inline-block">
          <Button>Download Robot Pack</Button>
        </a>
      )}
    </Card>
  );
}
