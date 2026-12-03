import asyncio

from app.integrations import keenable


def page(url, **structured):
    base = {"product_name": "x", "is_same_kind_of_item": True, "shape": "box", "length_cm": None, "width_cm": None, "height_cm": None, "diameter_cm": None, "weight_kg": None, "evidence": "quote"}
    return {"url": url, "title": url, "structured": {**base, **structured}}


def run(monkeypatch, pages, **kw):
    async def search(query, max_results=5):
        return [{"url": p["url"]} for p in pages]

    async def fetch(urls, schema, prompt=None):
        return [p for p in pages if p["url"] in urls]

    monkeypatch.setattr(keenable, "search", search)
    monkeypatch.setattr(keenable, "fetch", fetch)
    return asyncio.run(keenable.lookup_spec("widget", **kw))


def test_prefers_the_page_with_size_and_weight(monkeypatch):
    spec = run(monkeypatch, [page("https://a.example/1", weight_kg=0.21), page("https://b.example/2", weight_kg=0.25, length_cm=30, width_cm=10, height_cm=20)])
    assert spec.status == "sourced" and spec.source_url == "https://b.example/2"
    assert spec.size_m == (0.3, 0.2, 0.1) and spec.mass_kg == 0.25 and spec.retrieved_at


def test_never_invents_values(monkeypatch):
    spec = run(monkeypatch, [page("https://a.example/1"), page("https://b.example/2", weight_kg=5, is_same_kind_of_item=False), {"url": "https://c.example/3", "error": {"code": "target_paywalled"}}])
    assert spec.status == "not_found" and spec.mass_kg is None and spec.source_url is None


def test_implausible_numbers_are_dropped(monkeypatch):
    spec = run(monkeypatch, [page("https://a.example/1", weight_kg=999999, length_cm=30, width_cm=10, height_cm=20)])
    assert spec.status == "sourced" and spec.mass_kg is None and spec.size_m == (0.3, 0.2, 0.1)


def test_refresh_skips_the_source_already_shown(monkeypatch):
    pages = [page("https://a.example/1", weight_kg=1), page("https://b.example/2", weight_kg=2)]
    assert run(monkeypatch, pages, use_cache=False, exclude=("https://a.example/1",)).mass_kg == 2


def test_errors_are_reported_not_hidden(monkeypatch):
    async def search(query, max_results=5):
        raise keenable.KeenableError("Keenable rate limit reached; try again shortly")

    monkeypatch.setattr(keenable, "search", search)
    spec = asyncio.run(keenable.lookup_spec("widget"))
    assert spec.status == "error" and "rate limit" in spec.note
