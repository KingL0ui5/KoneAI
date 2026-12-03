"""The Protocol Pack order. What Keenable found is frozen and fingerprinted when the price is quoted; the same
fingerprint travels in the Creem checkout and is checked again before the paid download is built."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from kone_api import config
from kone_api.integrations import creem
from kone_api.store import now, save, store

EVIDENCE_MAX_AGE_S = 24 * 3600  # web figures older than a day must be searched again before they are sold
QUOTE_TTL_S = 3600


def bucket(name: str) -> dict:
    return store.setdefault(name, {})


def _age_s(iso: str) -> float:
    return (datetime.now(timezone.utc) - datetime.fromisoformat(iso.replace("Z", "+00:00"))).total_seconds()


def get_protocol(protocol_id: str) -> dict:
    p = bucket("protocols").get(protocol_id or "")
    if not p:
        raise HTTPException(404, "unknown protocol")
    return p


def current_shortlist(protocol_id: str) -> dict:
    """``hardware_shortlist/v1``: the categories searched so far for this protocol."""
    cats = list(bucket("shortlists").get(protocol_id, {}).values())
    stamps = [c["retrieved_at"] for c in cats if c.get("retrieved_at")]
    return {"schema": "hardware_shortlist/v1", "protocol_id": protocol_id, "requirements": get_protocol(protocol_id)["plan"]["requirements"],
            "categories": cats, "retrieved_at": min(stamps) if stamps else None,
            "evidence": {"numbers_found": sum(c["evidence"]["numbers_found"] for c in cats),
                         "verified": sum(c["evidence"]["verified"] for c in cats),
                         "products": sum(len(c["products"]) for c in cats)}}


def sellable_shortlist(protocol_id: str) -> dict:
    """The shortlist as it may be sold. Web figures older than a day are left out of the pack rather than sold stale."""
    s = current_shortlist(protocol_id)
    if s["evidence"]["products"] and _age_s(s["retrieved_at"]) > EVIDENCE_MAX_AGE_S:
        return {**s, "categories": [], "retrieved_at": None, "evidence": {"numbers_found": 0, "verified": 0, "products": 0},
                "left_out": "The hardware figures were read from the web more than a day ago, so they are not part of this pack."}
    return s


def fingerprint(protocol: dict, shortlist: dict) -> str:
    """sha256 of exactly what is being sold: the checked protocol with its plan, and the checked shortlist."""
    body = json.dumps({"protocol": protocol, "shortlist": shortlist}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


def make_quote(protocol_id: str) -> dict:
    # The pack is sold on the checked protocol. A hardware shortlist is included only while its web figures are fresh.
    protocol, shortlist = get_protocol(protocol_id), sellable_shortlist(protocol_id)
    if not protocol["evidence"]["verified"]:
        raise HTTPException(409, "No number of this protocol could be confirmed in its source: there is nothing checked to sell.")
    spec = creem.CATALOG["protocol_pack"]
    q = {"schema": "quote/v1", "quote_id": f"q_{uuid.uuid4().hex[:6]}", "kind": "protocol_pack", "protocol_id": protocol_id,
         "price_cents": spec["price"], "currency": spec["currency"], "creem_product_id": store["products"].get("protocol_pack"),
         "evidence_sha256": fingerprint(protocol, shortlist), "evidence_retrieved_at": shortlist["retrieved_at"] or protocol["source"].get("retrieved_at"),
         "evidence": {**shortlist["evidence"], "protocol_numbers_verified": protocol["evidence"]["verified"]},
         "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=QUOTE_TTL_S)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    bucket("protocol_quotes")[q["quote_id"]] = q
    save()
    return q


async def start_order(quote_id: str, account: str | None) -> dict:
    """Quote -> order (awaiting_payment) and a Creem checkout that carries the order id and the fingerprint."""
    from kone_api.jobs import orders as job_orders  # late import: jobs.orders settles our orders too

    q = bucket("protocol_quotes").get(quote_id or "")
    if not q:
        raise HTTPException(404, "unknown quote")
    if _age_s(q["expires_at"]) > 0:
        raise HTTPException(409, "This price has expired. Ask for the price again.")
    protocol, shortlist = get_protocol(q["protocol_id"]), sellable_shortlist(q["protocol_id"])
    if fingerprint(protocol, shortlist) != q["evidence_sha256"]:
        raise HTTPException(409, "The protocol or the shortlist changed after the price was given. Ask for the price again.")
    order = {"schema": "protocol_order/v1", "order_id": f"po_{uuid.uuid4().hex[:8]}", "quote_id": quote_id, "protocol_id": q["protocol_id"],
             "status": "awaiting_payment", "evidence_sha256": q["evidence_sha256"], "price_cents": q["price_cents"], "currency": q["currency"],
             "protocol": json.loads(json.dumps(protocol)), "shortlist": json.loads(json.dumps(shortlist)), "account": account,
             "payment": {"status": "pending", "creem_checkout_id": None}, "created_at": now()}
    bucket("protocol_orders")[order["order_id"]] = order
    if creem.mode() == "off":
        order["payment"]["creem_checkout_id"] = "dev_simulated"
        save()
        return {"order_id": order["order_id"], "mode": "dev_simulated", "checkout_url": f"{config.API_URL}/api/dev/pay-protocol/{order['order_id']}",
                "note": "No Creem key configured: this is a simulated payment, no Creem call was made."}
    try:
        out = await job_orders.start_checkout("protocol_pack", {"order_id": order["order_id"], "protocol_id": q["protocol_id"],
                                                               "account": account, "evidence_sha256": q["evidence_sha256"]})
    except RuntimeError as e:
        order["status"], order["error"] = "failed", "checkout could not be created"
        save()
        raise HTTPException(502, str(e)) from e
    order["payment"]["creem_checkout_id"] = out["checkout_id"]
    save()
    return {"order_id": order["order_id"], **out}


def mark_paid(order_id: str, proof: str) -> dict | None:
    order = bucket("protocol_orders").get(order_id)
    if order and order["status"] == "awaiting_payment":
        order["status"] = "paid"
        order["payment"].update(status="paid", proof=proof, paid_at=now())
        save()
    return order


async def confirm_with_creem(order: dict) -> None:
    """The buyer came back without the signed redirect (closed tab, no webhook): ask Creem directly."""
    from kone_api.jobs import orders as job_orders

    ck_id = order["payment"].get("creem_checkout_id")
    if order["status"] == "awaiting_payment" and ck_id in store["checkouts"]:
        try:
            if (await creem.get_checkout(ck_id)).get("status") == "completed":
                job_orders.settle(ck_id, "lookup")
        except RuntimeError:
            pass


def public(order: dict) -> dict:
    """The order without the frozen documents (those are in the pack)."""
    return {**{k: v for k, v in order.items() if k not in ("protocol", "shortlist")},
            "download_url": f"/api/protocol/orders/{order['order_id']}/protocol_pack.zip" if order["status"] == "paid" else None}


def _sources(protocol: dict, shortlist: dict) -> str:
    lines = ["# Sources", "", "Every number below was read from the page named next to it. \"verified\" means our code found the quoted",
             "text on that page and could read the number in it. Anything else is marked and was not used for a decision.", "",
             f"## Protocol: {protocol['title']}", "",
             f"Source: {protocol['source'].get('url') or 'text pasted by the customer'} (read {protocol['source'].get('retrieved_at')})", ""]
    for c in protocol["components"]:
        lines.append(f"- {c['name']}: {c['volume_ul']} µL [{c['evidence']}] \"{c['quote']}\"")
    for s in protocol["cycling"]:
        lines.append(f"- {s['name']}: {s['temp_c']} °C, {s['time_s']} s, x{s['cycles']} [{s['evidence']}] \"{s['quote']}\"")
    for cat in shortlist["categories"]:
        lines += ["", f"## {cat['label']}", "", f"Searches (Keenable, {cat['retrieved_at']}): " + "; ".join(cat["queries"]), ""]
        for p in cat["products"]:
            lines.append(f"### {p['name']}")
            for f, s in p["specs"].items():
                lines.append(f"- {f}: {s['value']} {s['unit']} [{s['evidence']}] {s['source_url']} \"{s['quote']}\"")
            lines.append("")
    return "\n".join(lines) + "\n"


def build_pack(order: dict) -> bytes:
    """The paid download. Refuses if the frozen documents no longer match the fingerprint that was paid for."""
    protocol, shortlist = order["protocol"], order["shortlist"]
    if order["status"] != "paid" or order["payment"]["status"] != "paid":
        raise HTTPException(402, "This Protocol Pack has not been paid for.")
    if fingerprint(protocol, shortlist) != order["evidence_sha256"]:
        raise HTTPException(409, "The stored documents do not match what was paid for.")
    plan = protocol["plan"]
    steps = io.StringIO()
    w = csv.writer(steps)
    w.writerow(["step", "phase", "volume_ul", "from_labware", "from_well", "to_labware", "to_well", "new_tip", "mix_cycles", "note"])
    for s in plan["steps"]:
        w.writerow([s["n"], s["phase"], s["volume_ul"], s["from"]["labware"], s["from"]["well"], s["to"]["labware"], s["to"]["well"],
                    "yes" if s["new_tip"] else "no", (s.get("mix_after") or {}).get("cycles", ""), s.get("note", "")])
    wells = io.StringIO()
    w = csv.writer(wells)
    w.writerow(["well", "role", "sample", "relative_concentration", "x_mm_from_A1_corner", "y_mm_from_A1_corner"])
    for name, info in plan["wells"].items():
        w.writerow([name, info["role"], info["sample"], info["relative_concentration"], *info["xy_mm"]])
    table = io.StringIO()
    w = csv.writer(table)
    w.writerow(["category", "product", "fit", "field", "value", "unit", "condition", "evidence", "source_url"])
    for cat in shortlist["categories"]:
        for p in cat["products"]:
            for f, s in p["specs"].items():
                w.writerow([cat["label"], p["name"], p["fit"]["status"], f, s["value"], s["unit"], s["condition"], s["evidence"], s["source_url"]])
    ev = shortlist["evidence"]
    readme = f"""# Protocol Pack ({order['order_id']})

{protocol['title']}: {protocol['summary']}

**Status: a checked protocol and its pipetting plan{", with a sourced hardware comparison" if ev["products"] else ""}. Nothing here was run on a real robot or checked at the bench.**

- Protocol source: {protocol['source'].get('url') or 'text pasted by the customer'}
- Numbers read from the protocol and confirmed in its text: {protocol['evidence']['verified']} of {protocol['evidence']['numbers_quoted']}
- Hardware figures confirmed on their pages: {f"{ev['verified']} of {ev['numbers_found']}, across {ev['products']} products" if ev["products"] else "no hardware was searched for this pack"}
- Evidence fingerprint (sha256): `{order['evidence_sha256']}`. The same value is in the Creem checkout for this order.

## Values we assumed (not from the source)
{chr(10).join('- ' + a for a in plan['assumptions']) or '- none'}

## What the source does not state
{chr(10).join('- ' + a for a in protocol['not_stated']) or '- nothing noted'}

## Contents
- `protocol.json`: the protocol as read, with the quote behind each number
- `run_plan.csv`: every transfer in order ({plan['totals']['transfers']} transfers, {plan['totals']['tips']} tips)
- `plate_map.csv`: what goes in each well, with well positions in millimetres
- `hardware_shortlist.json`, `hardware_comparison.csv`: {"the products compared and how each fits this protocol" if ev["products"] else "empty, no hardware was searched"}
- `SOURCES.md`: every page and quote
- `receipt.json`: the order, the payment proof and the fingerprint
"""
    receipt = {**public(order), "download_url": None, "fingerprint_rule": "sha256 of protocol.json plus hardware_shortlist.json, canonical JSON"}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in [("README.md", readme), ("protocol.json", json.dumps(protocol, indent=1, ensure_ascii=False)),
                              ("run_plan.csv", steps.getvalue()), ("plate_map.csv", wells.getvalue()),
                              ("hardware_shortlist.json", json.dumps(shortlist, indent=1, ensure_ascii=False)),
                              ("hardware_comparison.csv", table.getvalue()), ("SOURCES.md", _sources(protocol, shortlist)),
                              ("receipt.json", json.dumps(receipt, indent=1))]:
            z.writestr(name, content)
    return buf.getvalue()
