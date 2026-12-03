"""Labware search without the network: Keenable is faked, the page text and the spec building are real."""

import pytest
from fastapi.testclient import TestClient

from kone_api import labware, store
from kone_api.integrations import keenable
from kone_api.main import app

URL = "https://www.wellplate.com/96-well-standard-microplate-dimensions/"
TITLE = "96-Well Standard Microplate"
WELLPLATE = ("The length of the 96-well standard microplate is 127.71 mm x the width 85.43 mm and the height is 14.10 mm. "
             "The 96-well standard format microplate has 12 columns (1-12) and 8 rows (A-H).\n\n| L | 127.71 mm |\n| W | 85.43 mm |\n"
             "| H | 14.10 mm |\n| P | 9.00 mm |\n| D | 6.94 mm |\n| Columns (1-12) | 12 |\n| Rows (A-H) | 8 |")
KINDS = {"well_plate", "tube_rack", "tube", "tip_box", "dish", "beaker", "bottle", "box", "pipette", "instrument"}
SOURCE = {"url": URL, "title": TITLE, "retrieved_at": "2026-12-03T15:30:00Z", "method": "text"}


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "STORE_FILE", tmp_path / "store.json")
    monkeypatch.setenv("KEENABLE_API_KEY", "")
    for key in [k for k in store.store["web"] if k.startswith("labware:")]:
        del store.store["web"][key]
    yield TestClient(app)
    for key in [k for k in store.store["web"] if k.startswith("labware:")]:
        del store.store["web"][key]


def fake_web(monkeypatch, pages, fail=None):
    """Keenable answering with ``pages`` (one read result per URL); ``fail`` makes the search raise."""
    calls = []

    async def search(query, n=5):
        calls.append(query)
        if fail:
            raise fail
        return [{"url": p["url"], "title": p.get("title")} for p in pages]

    async def read_structured(urls, schema, max_age_hours=24):
        assert schema is keenable.LABWARE_SCHEMA
        return [p for p in pages if p["url"] in urls]

    monkeypatch.setattr(keenable, "search", search)
    monkeypatch.setattr(keenable, "read_structured", read_structured)
    return calls


def check_spec(spec):
    assert spec["schema"] == "labware_spec/v1" and spec["id"] and spec["name"] and spec["kind"] in KINDS
    assert len(spec["size_m"]) == 3 and all(0.002 <= v <= 1.0 for v in spec["size_m"])
    assert spec["source"]["method"] in ("structured", "text", "default") and spec["confidence"] in ("read", "partial", "default")
    if spec["grid"]:
        assert set(spec["grid"]) == {"rows", "cols", "pitch_m", "hole_diameter_m", "depth_m"}
        assert spec["grid"]["rows"] >= 1 and spec["grid"]["cols"] >= 1 and spec["grid"]["pitch_m"] > 0


def test_keyless_page_is_read_from_its_text(client, monkeypatch):
    calls = fake_web(monkeypatch, [{"url": URL, "title": TITLE, "content": WELLPLATE, "answer_error": {"code": "summary_failed"}},
                                   {"url": "https://cards.keenable.ai/x", "title": "card", "content": WELLPLATE},
                                   {"url": "https://example.com/gone", "error": {"code": "fetch_failed"}}])
    out = client.get("/api/labware/search", params={"q": " 96 well  plate "}).json()
    assert calls == ["96 well plate dimensions mm technical data"]
    assert out["query"] == "96 well plate" and out["search_provider"] == "Keenable (keyless public endpoint)" and "error" not in out
    assert out["searched"] == [URL, "https://example.com/gone"]
    asset, standard = out["assets"]  # one sized page, topped up with the kind's standard size
    assert standard["id"] == "plate_96" and standard["spec"]["confidence"] == "default"
    spec = asset["spec"]
    check_spec(spec)
    assert spec["id"] == asset["id"] == "labware_96_well_standard_microplate" and spec["kind"] == "well_plate"
    assert spec["source"]["method"] == "text" and spec["source"]["url"] == URL and spec["source"]["retrieved_at"]
    assert spec["confidence"] == "read" and spec["size_m"] == [0.12771, 0.08543, 0.0141]
    assert (spec["grid"]["rows"], spec["grid"]["cols"], spec["grid"]["pitch_m"]) == (8, 12, 0.009)
    assert asset["kind"] == "labware" and asset["glyph"] == "plate" and asset["placeholder"] is True and asset["source_url"] == URL
    assert asset["name"] == TITLE and asset["note"].startswith("127.7 × 85.4 × 14.1 mm · 8 × 12, 9 mm pitch · wellplate.com")
    client.get("/api/labware/search", params={"q": "96 WELL plate"})
    assert len(calls) == 1  # the second lookup came from the cache
    client.get("/api/labware/search", params={"q": "96 well plate", "refresh": True})
    assert len(calls) == 2


def test_keyed_page_uses_the_structured_read(client, monkeypatch):
    structured = {"product_name": "Acme 24-Place Tube Rack", "manufacturer": "Acme", "length_mm": 95, "width_mm": 246, "height_mm": 70,
                  "diameter_mm": None, "rows": 12, "columns": 2, "pitch_mm": 20, "well_diameter_mm": 17.5, "well_depth_mm": None,
                  "volume_ml": 15}
    fake_web(monkeypatch, [{"url": "https://acme.example/rack", "title": "Rack | Acme", "structured": structured}])
    asset, *standard = client.get("/api/labware/search", params={"q": "15 mL rack"}).json()["assets"]
    assert [a["id"] for a in standard] == ["rack_15ml", "rack_50ml"]
    spec = asset["spec"]
    check_spec(spec)
    assert spec["source"]["method"] == "structured" and spec["confidence"] == "read" and spec["kind"] == "tube_rack"
    assert spec["name"] == "Acme 24-Place Tube Rack" and spec["id"] == "labware_acme_24_place_tube_rack"
    assert spec["size_m"] == [0.246, 0.095, 0.07]  # length >= width
    assert spec["grid"] == {"rows": 2, "cols": 12, "pitch_m": 0.02, "hole_diameter_m": 0.0175, "depth_m": None}  # cols along the length
    assert asset["glyph"] == "rack" and asset["note"] == "246 × 95 × 70 mm · 2 × 12, 20 mm pitch · acme.example"


def test_page_with_nothing_usable_gives_the_standard_size(client, monkeypatch):
    fake_web(monkeypatch, [{"url": "https://example.com/blog", "title": "Our lab blog", "content": "We like plates. Contact us."}])
    out = client.get("/api/labware/search", params={"q": "96 well plate"}).json()
    [asset] = out["assets"]
    check_spec(asset["spec"])
    assert asset["id"] == "plate_96" and asset["spec"]["confidence"] == "default" and asset["spec"]["source"]["method"] == "default"
    assert asset["spec"]["source"]["retrieved_at"] is None and asset["note"].endswith("standard size")
    assert out["searched"] == ["https://example.com/blog"] and "error" not in out


def test_failed_lookup_gives_the_standard_size_and_an_error(client, monkeypatch):
    fake_web(monkeypatch, [], fail=RuntimeError("keenable is down"))
    r = client.get("/api/labware/search", params={"q": "pipette tip box"})
    out = r.json()
    assert r.status_code == 200 and "keenable is down" in out["error"] and out["searched"] == []
    assert [a["id"] for a in out["assets"]] == ["tip_box"] and out["assets"][0]["spec"]["confidence"] == "default"


def test_empty_query_is_rejected(client):
    assert client.get("/api/labware/search", params={"q": "   "}).status_code == 422
    assert client.get("/api/labware/search").status_code == 422


@pytest.mark.parametrize("text, kind", [
    ("15 mL tube rack", "tube_rack"), ("pipette tip box", "tip_box"), ("falcon tube", "tube"), ("petri dish", "dish"),
    ("96-well microplate", "well_plate"), ("250 mL beaker", "beaker"), ("Erlenmeyer flask", "bottle"), ("multiple track units", "box"),
    ("pipette", "pipette"), ("single channel pipette 100-1000 uL", "pipette"), ("micropipette", "pipette"), ("pipettor", "pipette"),
    ("pipette tips", "tip_box"), ("200 uL pipette tip", "tip_box"), ("centrifuge", "instrument"), ("benchtop microcentrifuge", "instrument"),
    ("centrifuge tube", "tube"), ("microcentrifuge tube rack", "tube_rack"), ("thermocycler", "instrument"), ("thermal cycler", "instrument"),
    ("qPCR machine", "instrument"), ("96-well PCR plate", "well_plate"), ("vortex mixer", "instrument"), ("plate reader", "instrument"),
    ("heat block", "instrument"), ("analytical balance", "instrument"), ("plate shaker", "instrument"), ("CO2 incubator", "instrument"),
])
def test_classify(text, kind):
    assert labware.classify(text) == kind


def test_spec_from_fields_needs_a_plausible_outer_size():
    assert labware.spec_from_fields("Huge", "box", {"length_mm": 1200, "width_mm": 80, "height_mm": 20}, SOURCE) is None
    assert labware.spec_from_fields("Tiny", "well_plate", {"length_mm": 127, "width_mm": 1.5, "height_mm": 14}, SOURCE) is None
    assert labware.spec_from_fields("No width", "box", {"length_mm": 127, "height_mm": 14}, SOURCE) is None
    assert labware.spec_from_fields("No height", "dish", {"diameter_mm": 90}, SOURCE) is None


def test_spec_from_fields_fills_gaps_from_the_default():
    plate = labware.spec_from_fields("Plate", "well_plate", {"length_mm": 127.8, "width_mm": 85.5}, SOURCE)
    default = labware.default_spec("well_plate")
    assert plate["confidence"] == "partial" and plate["size_m"] == [0.1278, 0.0855, default["size_m"][2]] and plate["grid"] is None
    assert labware.to_asset(plate)["note"].endswith("layout or height not stated · wellplate.com")
    dish = labware.spec_from_fields("Dish", "dish", {"length_mm": 90, "height_mm": 15, "rows": 2, "columns": 2, "pitch_mm": 9}, SOURCE)
    assert dish["confidence"] == "read" and dish["size_m"] == [0.09, 0.09, 0.015] and dish["grid"] is None
    assert labware.to_asset(dish)["note"] == "Ø 90 × 15 mm · wellplate.com"
    box = labware.spec_from_fields("Box", "box", {"length_mm": 100, "width_mm": 130, "height_mm": 50}, SOURCE)
    assert box["confidence"] == "read" and box["size_m"] == [0.13, 0.1, 0.05] and box["grid"] is None


def test_catalog_lists_the_standard_sizes(client):
    assets = client.get("/api/labware/catalog").json()["assets"]
    assert len(assets) == 13 and {a["id"] for a in assets} >= {"plate_96", "rack_15ml", "tip_box", "tube_15ml"}
    for asset in assets:
        check_spec(asset["spec"])
        assert asset["spec"]["confidence"] == "default" and asset["id"] == asset["spec"]["id"] and asset["kind"] == "labware"
        assert asset["glyph"] in ("plate", "rack", "dish", "tips", "beaker", "bottle", "box", "pipette", "instrument") and asset["note"].endswith("standard size")
    assert labware.default_spec("well_plate")["id"] == "plate_96"


def test_pipette_stands_upright_in_its_stand():
    full = labware.spec_from_fields("P1000", "pipette", {"length_mm": 242, "width_mm": 35, "height_mm": 70}, SOURCE)
    check_spec(full)
    assert full["kind"] == "pipette" and full["size_m"] == [0.07, 0.05, 0.242] and full["grid"] is None and full["confidence"] == "read"
    assert labware.to_asset(full)["glyph"] == "pipette" and labware.to_asset(full)["note"] == "70 × 50 × 242 mm · wellplate.com"
    only_length = labware.spec_from_fields("P200", "pipette", {"length_mm": 238, "rows": 8, "columns": 12, "pitch_mm": 9}, SOURCE)
    assert only_length["size_m"] == [0.06, 0.06, 0.238] and only_length["grid"] is None and only_length["confidence"] == "partial"
    assert labware.to_asset(only_length)["note"].endswith("stand footprint not stated · wellplate.com")
    assert labware.spec_from_fields("Tip", "pipette", {"length_mm": 53}, SOURCE) is None
    assert labware.spec_from_fields("No size", "pipette", {"volume_ml": 1}, SOURCE) is None


def test_instrument_is_a_box_without_a_grid():
    fields = {"length_mm": 225, "width_mm": 230, "height_mm": 130, "rows": 2, "columns": 6, "pitch_mm": 20}
    spec = labware.spec_from_fields("MiniSpin", "instrument", fields, SOURCE)
    check_spec(spec)
    assert spec["kind"] == "instrument" and spec["size_m"] == [0.23, 0.225, 0.13] and spec["grid"] is None and spec["confidence"] == "read"
    assert labware.to_asset(spec)["glyph"] == "instrument"
    assert labware.spec_from_fields("Rotor", "instrument", {"length_mm": 120, "width_mm": 30, "height_mm": 90}, SOURCE) is None


def _sized(i, **fields):
    return {"url": f"https://shop{i}.example/p", "title": f"Page {i}", "structured": {"product_name": f"Acme item {i}", **fields}}


def test_search_for_a_pipette_gives_pipettes(client, monkeypatch):
    fake_web(monkeypatch, [_sized(i, length_mm=240 + i, width_mm=30, height_mm=60) for i in range(8)]
             + [{"url": "https://shop9.example/p", "title": "Pipette tips", "structured": {"product_name": "Tips for this pipette", "length_mm": 250}}])
    assets = client.get("/api/labware/search", params={"q": "single channel pipette"}).json()["assets"]
    assert len(assets) == labware.MAX_ASSETS == 8 and len({a["id"] for a in assets}) == 8
    for i, asset in enumerate(assets):
        check_spec(asset["spec"])
        assert asset["spec"]["kind"] == "pipette" and asset["glyph"] == "pipette" and asset["spec"]["size_m"] == [0.06, 0.05, (240 + i) / 1000]
    assert all(a["spec"]["confidence"] == "read" for a in assets)  # enough sized pages: no standard sizes added


def test_search_tops_up_with_the_standard_sizes(client, monkeypatch):
    fake_web(monkeypatch, [_sized(0, length_mm=242), {"url": "https://example.com/blog", "title": "Blog", "content": "We like pipettes."}])
    assets = client.get("/api/labware/search", params={"q": "pipette"}).json()["assets"]
    assert [a["id"] for a in assets] == ["labware_acme_item_0", "pipette"] and assets[1]["note"].endswith("standard size")
    assert [a["spec"]["kind"] for a in assets] == ["pipette", "pipette"]
    fake_web(monkeypatch, [_sized(1, length_mm=260, width_mm=470, height_mm=230)])
    assets = client.get("/api/labware/search", params={"q": "PCR thermal cycler"}).json()["assets"]
    assert [a["id"] for a in assets] == ["labware_acme_item_1", "thermocycler"] and assets[0]["spec"]["size_m"] == [0.47, 0.26, 0.23]
    fake_web(monkeypatch, [])
    assert [a["id"] for a in client.get("/api/labware/search", params={"q": "plate reader"}).json()["assets"]] == ["centrifuge_mini"]
    assert [a["id"] for a in client.get("/api/labware/search", params={"q": "vortex mixer"}).json()["assets"]] == ["vortex"]


def test_bench_planner_may_place_the_new_entries():
    assert {"pipette", "centrifuge_mini", "thermocycler", "vortex"} <= set(labware.PLAN_TOOL["input_schema"]["properties"]["pieces"]["items"]["properties"]["key"]["enum"])
    assert labware.plan_key("single channel pipette") == "pipette" and labware.plan_key("pipette tip box 200 uL") == "tip_box"
