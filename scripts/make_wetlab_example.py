"""Run the wet-lab chain once for real and save the result as the example the website shows first.

    uv run python scripts/make_wetlab_example.py [protocol page url]

Calls Keenable and Claude (needs ANTHROPIC_API_KEY). Writes contracts/protocol.example.json and
contracts/hardware_shortlist.example.json.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

from kone_api.wetlab import hardware
from kone_api.wetlab.protocol import finish_protocol, read_protocol

ROOT = Path(__file__).resolve().parent.parent
URL = "https://sigmaaldrich.com/US/en/technical-documents/protocol/genomics/qpcr/qpcr-efficiency-determination"


async def main() -> None:
    t = time.time()
    protocol = await read_protocol(url=sys.argv[1] if len(sys.argv) > 1 else URL)
    protocol["protocol_id"] = protocol["plan"]["protocol_id"] = "p_demo_qpcr"
    print(f"protocol read in {time.time() - t:.0f} s: {protocol['title']}, {protocol['evidence']}")
    req, dil = protocol["plan"]["requirements"], protocol["plan"]["dilution_series"]
    t = time.time()
    cats = await asyncio.gather(*[hardware.shortlist_category(c, req, dil) for c in hardware.CATEGORIES])
    print(f"shortlist built in {time.time() - t:.0f} s")
    for c in cats:
        print(f"  {c['label']}: {[p['name'] + ' (' + p['fit']['status'] + ')' for p in c['products']]} {c['evidence']}")
    stamps = [c["retrieved_at"] for c in cats]
    shortlist = {"schema": "hardware_shortlist/v1", "protocol_id": protocol["protocol_id"], "requirements": req, "categories": cats,
                 "retrieved_at": min(stamps)}
    (ROOT / "contracts" / "protocol.example.json").write_text(json.dumps(protocol, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (ROOT / "contracts" / "hardware_shortlist.example.json").write_text(json.dumps(shortlist, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
