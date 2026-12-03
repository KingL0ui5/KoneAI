import asyncio

from app.llm.generate import brief_from_prompt, parse_rules

DEMO = "I run a 2,000 m² warehouse. We pack phone cases (15×8×2 cm), cable reels (10 cm across) and 5 kg paint tins into shipping cartons."


def test_rules_read_items_sizes_and_weights():
    parsed = parse_rules(DEMO)
    assert parsed["floor_area_m2"] == 2000
    assert [i["name"] for i in parsed["items"]] == ["phone case", "cable reel", "paint tin"]
    assert parsed["items"][0]["size_cm"] == [15, 8, 2]
    assert parsed["items"][1]["diameter_cm"] == 10
    assert parsed["items"][2]["mass_kg"] == 5


def test_brief_marks_what_is_estimated():
    brief = asyncio.run(brief_from_prompt(DEMO))
    case, reel, tin = brief.items
    assert case.size_source == "prompt" and case.mass_estimated and case.lookup_status == "pending"
    assert reel.shape == "cylinder" and reel.size_source == "estimate"
    assert tin.mass_kg == 5 and not tin.mass_estimated
    assert all(i.source_url is None for i in brief.items)


def test_empty_prompt_says_items_are_examples():
    brief = asyncio.run(brief_from_prompt(""))
    assert brief.items and any("example items" in a for a in brief.assumptions)
