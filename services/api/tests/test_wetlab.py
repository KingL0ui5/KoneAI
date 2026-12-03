"""The wet-lab flow without the network: the pipetting plan, the quote check that keeps AI-read numbers honest,
the hardware fit rules and the Protocol Pack order (quote, payment proof, fingerprint, paid-only download)."""

import hashlib
import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from kone_api import config, store
from kone_api.integrations import creem
from kone_api.jobs import orders as job_orders
from kone_api.main import app
from kone_api.wetlab import evidence, hardware, orders
from kone_api.wetlab.plan import dilution_error, make_plan, well_xy_mm
from kone_api.wetlab.protocol import finish_protocol

PAGE = """## Reaction set-up
| Component | Volume (μL) |
| 2× SYBR Green ReadyMix | 10 |
| Forward primer (10 μM) | 0.9 |
Add 5 μL of template to each well. The total reaction volume is 20 µL.
Dilute the DNA through a 1:10 series covering 5 dilution points. Run 40 cycles of 95 °C for 5 s."""

DRAFT = {
    "title": "Test qPCR", "is_qpcr": True, "assay": "SYBR Green qPCR", "chemistry": "SYBR Green", "summary": "A test.",
    "reaction_volume_ul": 20, "reaction_volume_quote": "The total reaction volume is 20 µL.",
    "components": [
        {"name": "ReadyMix", "role": "master_mix", "volume_ul": 10, "final_concentration": "1X", "quote": "2× SYBR Green ReadyMix | 10"},
        {"name": "Template", "role": "template", "volume_ul": 5, "final_concentration": "", "quote": "Add 5 μL of template to each well."},
        {"name": "Probe", "role": "probe", "volume_ul": 1, "final_concentration": "", "quote": "Add 1 µL of probe"},  # not on the page
    ],
    "cycling": [{"name": "denaturation", "temp_c": 95, "time_s": 5, "cycles": 40, "quote": "Run 40 cycles of 95 °C for 5 s."}],
    "standard_curve": {"stated": True, "points": 5, "dilution_factor": 10, "quote": "1:10 series covering 5 dilution points"},
    "replicates": 3, "replicates_quote": "", "not_stated": ["The number of replicates is not stated."],
}
SOURCE = {"kind": "pasted_text", "url": None, "title": "Pasted protocol", "text": PAGE, "retrieved_at": "2026-12-03T13:00:00Z"}


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "STORE_FILE", tmp_path / "store.json")
    monkeypatch.setenv("CREEM_API_KEY", "")  # never touch Creem from tests
    yield TestClient(app)
    for name in ("protocols", "shortlists", "protocol_quotes", "protocol_orders"):
        store.store.pop(name, None)
    store.store["checkouts"].clear()


def _shortlist(req, dil, retrieved_at=None):
    specs = {"volume_min_ul": {"value": 0.5, "unit": "µL", "condition": "", "quote": "0.5-10 µL", "source_url": "https://maker.example/p", "evidence": "verified"},
             "volume_max_ul": {"value": 10, "unit": "µL", "condition": "", "quote": "0.5-10 µL", "source_url": "https://maker.example/p", "evidence": "verified"},
             "systematic_error_pct": {"value": 1.0, "unit": "± %", "condition": "at 10 µL", "quote": "±1.0%", "source_url": "https://maker.example/p", "evidence": "verified"}}
    return {"id": "pipette", "label": "Pipette", "need": "x", "fields": [], "queries": ["q"], "results_seen": 3,
            "retrieved_at": retrieved_at or store.now(), "search_provider": "Keenable",
            "products": [{"name": "Maker P10", "maker": "Maker", "why": "", "url": "https://maker.example/p", "pages_read": [], "specs": specs,
                          "notes": [], "fit": hardware.fit("pipette", specs, req, dil)}],
            "evidence": {"numbers_found": 3, "verified": 3}}


@pytest.fixture()
def protocol(client):
    p = finish_protocol(DRAFT, SOURCE, "p_test")
    orders.bucket("protocols")["p_test"] = p
    orders.bucket("shortlists")["p_test"] = {"pipette": _shortlist(p["plan"]["requirements"], p["plan"]["dilution_series"])}
    return p


def test_numbers_must_be_readable_in_their_quote():
    assert evidence.number_in_quote(20, "volume is 20 µL") and not evidence.number_in_quote(20, "volume is 200 µL")
    assert evidence.number_in_quote(0.9, "primer | 0.9") and evidence.number_in_quote(12.5, "12,5 µl")
    assert evidence.number_in_quote(38125, "$38,125.00") and not evidence.number_in_quote(6, "six-axis arm")
    assert evidence.check(5, "Add 5 µL of template to each well.", PAGE) == "verified"  # µ and μ are the same sign
    assert evidence.check(5, "Add 5 µL of probe", PAGE) == "quote_not_found"


def test_only_confirmed_numbers_reach_the_plan():
    p = finish_protocol(DRAFT, SOURCE, "p_x")
    assert p["reaction_volume_ul"] == 20 and p["template_volume_ul"] == 5 and p["standard_curve"]["points"] == 5
    assert [c["evidence"] for c in p["components"]] == ["verified", "verified", "quote_not_found"]
    assert p["replicates"] is None  # no quote, so not trusted; the plan says it assumed three
    assert any("Replicates" in a for a in p["plan"]["assumptions"])
    assert p["evidence"] == {**p["evidence"], "numbers_quoted": 6, "verified": 5}


def test_plan_lays_out_the_plate_and_the_dilution_series():
    plan = make_plan(finish_protocol(DRAFT, SOURCE, "p_x"))
    assert well_xy_mm("A1") == [14.38, 11.24] and well_xy_mm("H12") == [113.38, 74.24]
    d = plan["dilution_series"]
    assert (d["transfer_ul"], d["diluent_ul"], d["points"]) == (10.0, 90.0, 5)
    assert plan["wells"]["A1"]["sample"] == "S1" and plan["wells"]["E3"]["sample"] == "S5" and plan["wells"]["F1"]["role"] == "no_template_control"
    assert plan["totals"]["wells"] == 24 and plan["reaction"]["master_mix_volume_ul"] == 15
    serial = [s for s in plan["steps"] if s["phase"] == "dilution_series" and s.get("mix_after")]
    assert len(serial) == 4 and all(s["new_tip"] for s in serial)
    assert plan["requirements"]["smallest_volume_ul"] == 5 and plan["requirements"]["dilution_transfer_ul"] == 10.0


def test_dilution_error_grows_with_every_step():
    err = dilution_error(5, 10, 5)
    assert err[0]["concentration_error_pct"] == 0 and err[1]["concentration_error_pct"] < err[4]["concentration_error_pct"]
    assert 35 < err[4]["concentration_error_pct"] < 50  # 5% on both volumes, four steps


def test_fit_uses_verified_numbers_only():
    req = {"smallest_volume_ul": 2, "reaction_volume_ul": 20, "well_pitch_mm": 9.0}
    spec = lambda v, e="verified": {"value": v, "unit": "", "condition": "", "quote": "", "source_url": "u", "evidence": e}  # noqa: E731
    assert hardware.fit("pipette", {"volume_min_ul": spec(0.5), "volume_max_ul": spec(10)}, req)["status"] == "fits"
    assert hardware.fit("pipette", {"volume_min_ul": spec(5), "volume_max_ul": spec(50)}, req)["status"] == "does_not_fit"
    assert hardware.fit("pipette", {"volume_min_ul": spec(0.5, "quote_not_found")}, req)["status"] == "unknown"
    assert hardware.fit("qpcr_instrument", {"wells": spec(384)}, req)["status"] == "does_not_fit"
    assert hardware.fit("robot_arm", {"repeatability_mm": spec(0.03)}, req)["status"] == "fits"
    pages = {"https://a.example": {"title": "", "text": "Pose repeatability | ± 0.03 mm. Reach 0.5 m."}}
    got = hardware.check_values([
        {"field": "repeatability_mm", "value": 0.03, "stated": 0.03, "condition": "", "quote": "Pose repeatability | ± 0.03 mm", "source_url": "https://a.example"},
        {"field": "reach_mm", "value": 500, "stated": 0.5, "condition": "", "quote": "Reach 0.5 m", "source_url": "https://a.example"},
        {"field": "payload_kg", "value": 3, "stated": 3, "condition": "", "quote": "Payload 3 kg", "source_url": "https://a.example"},
        {"field": "axes", "value": 6, "stated": 6, "condition": "", "quote": "6 axes", "source_url": "https://other.example"},
    ], hardware.CATEGORIES["robot_arm"]["fields"], pages)
    assert {k: v["evidence"] for k, v in got.items()} == {"repeatability_mm": "verified", "reach_mm": "verified", "payload_kg": "quote_not_found",
                                                          "axes": "page_not_read"}


def test_pack_is_sold_with_its_fingerprint_and_only_after_payment(client, protocol):
    quote = client.post("/api/protocol/p_test/quote").json()
    assert quote["price_cents"] == 1900 and quote["currency"] == "EUR" and len(quote["evidence_sha256"]) == 64
    out = client.post("/api/protocol/checkout", json={"quote_id": quote["quote_id"], "account": "acct_t"}).json()
    assert out["mode"] == "dev_simulated"
    url = f"/api/protocol/orders/{out['order_id']}"
    assert client.get(url).json()["status"] == "awaiting_payment" and client.get(url + "/protocol_pack.zip").status_code == 402
    assert client.get(f"/api/dev/pay-protocol/{out['order_id']}", follow_redirects=False).status_code == 307
    order = client.get(url).json()
    assert order["status"] == "paid" and order["evidence_sha256"] == quote["evidence_sha256"] and "protocol" not in order
    names = zipfile.ZipFile(io.BytesIO(client.get(url + "/protocol_pack.zip").content)).namelist()
    assert {"README.md", "protocol.json", "run_plan.csv", "plate_map.csv", "hardware_comparison.csv", "SOURCES.md", "receipt.json"} <= set(names)
    orders.bucket("protocol_orders")[out["order_id"]]["shortlist"]["categories"][0]["products"][0]["name"] = "Swapped"
    assert client.get(url + "/protocol_pack.zip").status_code == 409  # the stored documents no longer match what was paid for


def test_quote_refuses_stale_or_changed_evidence(client, protocol):
    quote = client.post("/api/protocol/p_test/quote").json()
    orders.bucket("shortlists")["p_test"]["pipette"]["products"][0]["specs"]["volume_max_ul"]["value"] = 20
    assert client.post("/api/protocol/checkout", json={"quote_id": quote["quote_id"]}).status_code == 409
    orders.bucket("shortlists")["p_test"]["pipette"]["retrieved_at"] = "2026-11-30T10:00:00Z"
    stale = client.post("/api/protocol/p_test/quote")
    assert stale.status_code == 200 and stale.json()["evidence"]["products"] == 0  # stale web figures are left out, not sold
    orders.bucket("shortlists")["p_test"] = {}
    assert client.post("/api/protocol/p_test/quote").status_code == 200  # no hardware searched: the checked protocol is still sold
    orders.bucket("protocols")["p_test"]["evidence"]["verified"] = 0
    assert client.post("/api/protocol/p_test/quote").status_code == 409  # nothing confirmed, nothing to sell


def test_creem_signed_return_settles_the_order_once(client, protocol, monkeypatch):
    monkeypatch.setenv("CREEM_API_KEY", "creem_test_abc")
    sent = {}

    async def product_id(kind):
        return "prod_test"

    async def create_checkout(product, request_id, success_url, metadata, custom_price=None):
        sent.update(request_id=request_id, metadata=metadata)
        return {"id": "ch_1", "checkout_url": "https://creem.io/test/checkout/ch_1"}

    remote = {"status": "completed", "metadata": {}}

    async def get_checkout(checkout_id):
        return remote

    monkeypatch.setattr(job_orders, "product_id", product_id)
    monkeypatch.setattr(creem, "create_checkout", create_checkout)
    monkeypatch.setattr(creem, "get_checkout", get_checkout)
    quote = client.post("/api/protocol/p_test/quote").json()
    out = client.post("/api/protocol/checkout", json={"quote_id": quote["quote_id"], "account": "acct_t"}).json()
    assert out["mode"] == "creem_test" and sent["request_id"] == out["order_id"] and sent["metadata"]["evidence_sha256"] == quote["evidence_sha256"]

    def back(order_id="ord_1"):
        parts = f"checkout_id=ch_1|order_id={order_id}|request_id={out['order_id']}"
        sig = hashlib.sha256(f"{parts}|salt=creem_test_abc".encode()).hexdigest()
        return f"/api/creem/return?{parts.replace('|', '&')}&signature={sig}"

    assert client.get(back() + "0", follow_redirects=False).status_code == 401  # forged signature
    remote["metadata"] = {"evidence_sha256": "0" * 64}
    assert client.get(back(), follow_redirects=False).status_code == 409  # paid for a different set of sources
    remote["metadata"] = {"evidence_sha256": quote["evidence_sha256"]}
    r = client.get(back(), follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"].endswith(f"/studio/p_test/pack?order={out['order_id']}")
    order = client.get(f"/api/protocol/orders/{out['order_id']}").json()
    assert order["status"] == "paid" and order["payment"]["proof"] == "signed_redirect+lookup"
    assert client.get(back(), follow_redirects=False).status_code == 307 and store.store["checkouts"]["ch_1"]["proof"] == "signed_redirect+lookup"


def test_a_comment_after_an_empty_key_is_not_a_key(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text("CREEM_API_KEY=        # a creem_test_ key uses the sandbox\n"
                                   "LLM_MODEL=claude-haiku-5-5  # default\nSIM_TOKEN_SECRET = \"a #1 secret\"  # quoted values keep their #\n")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "KEY_FILE", tmp_path / "none.yml")
    for name in ("CREEM_API_KEY", "LLM_MODEL", "SIM_TOKEN_SECRET"):
        monkeypatch.delenv(name, raising=False)
    config._load_env()
    assert creem.mode() == "off" and config.os.environ["LLM_MODEL"] == "claude-haiku-5-5"
    assert config.os.environ["SIM_TOKEN_SECRET"] == "a #1 secret"


def test_the_dilution_series_runs_in_the_pipetting_cell(client, protocol):
    run = client.post("/api/protocol/p_test/simulate", json={}).json()
    assert run["schema"] == "pipetting_run/v1" and run["metrics"]["missed"] == 0
    assert all(abs(s["error_pct"]) < 0.01 for s in run["standards"])  # exact volumes, tip on target: the standards are right
    bad = client.post("/api/protocol/p_test/simulate", json={"labware_offset_mm": [3, 0], "systematic_pct": "nonsense"}).json()
    assert bad["metrics"]["missed"] > 0 and bad["params"]["systematic_pct"] == 0  # a rack 3 mm off is missed; bad input is ignored
    assert client.post("/api/protocol/p_none/simulate", json={}).status_code == 404
    whole = client.post("/api/protocol/p_test/simulate", json={"phases": ["template", "master_mix", "dilution_series", "nonsense"]}).json()
    assert whole["phases"] == ["dilution_series", "master_mix", "template"] and whole["steps_run"] > run["steps_run"] and whole["metrics"]["missed"] == 0


def test_a_dropped_paper_keeps_its_file_name_as_the_source():
    import asyncio

    from kone_api.wetlab.protocol import read_source

    source = asyncio.run(read_source(None, "Each 20 ul reaction contained 10 ul of master mix.", "Smith 2024 methods"))
    assert source["kind"] == "uploaded_file" and source["title"] == "Smith 2024 methods" and source["url"] is None
    assert asyncio.run(read_source(None, "Each 20 ul reaction contained 10 ul of master mix."))["kind"] == "pasted_text"


def test_finish_protocol_survives_entries_that_are_not_objects():
    from kone_api.wetlab.protocol import finish_protocol

    text = "Each 20 ul reaction contained 10 ul of master mix. 95 C for 15 s, 40 cycles."
    source = {"kind": "pasted_text", "url": None, "title": "Pasted protocol", "text": text, "retrieved_at": "2025-01-01T00:00:00Z"}
    draft = {"title": "Test", "is_qpcr": True, "reaction_volume_ul": 20, "reaction_volume_quote": "Each 20 ul reaction",
             "components": ["water", None, 7, {"name": "master mix", "role": "master_mix", "volume_ul": 10, "final_concentration": "",
                                               "quote": "10 ul of master mix"}],
             "cycling": ["denaturation", {"name": "denaturation", "temp_c": 95, "time_s": 15, "cycles": 40, "quote": "95 C for 15 s"}, 3],
             "standard_curve": "none", "replicates": "three", "replicates_quote": None, "not_stated": "nothing"}
    protocol = finish_protocol(draft, source)
    assert protocol["schema"] == "protocol/v1" and protocol["plan"]
    assert [c["name"] for c in protocol["components"]] == ["water", "master mix"]
    assert protocol["components"][0]["volume_ul"] is None and protocol["components"][0]["role"] == "other"
    assert protocol["components"][1]["volume_ul"] == 10
    assert [s["temp_c"] for s in protocol["cycling"]] == [None, 95]
    assert protocol["standard_curve"]["stated"] is False and protocol["replicates"] is None and protocol["not_stated"] == []
    assert finish_protocol({"components": None, "cycling": "x"}, source)["components"] == []
