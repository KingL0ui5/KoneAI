# Kone — from a lab protocol to a proven robot run

> **Give Kone a protocol — a sentence, a link or a paper — and it hands back a robot-ready pipetting plan,
> proven in simulation, with the hardware to run it. Every number cites its source.**

Demo protocol: **qPCR**, the most common protocol in biotech.
Demo story and timed script: [DEMO_SCRIPT.md](DEMO_SCRIPT.md).

---

## Contents

1. [Why we built this](#1-why-we-built-this)
2. [What Kone does](#2-what-kone-does)
3. [How it works](#3-how-it-works)
4. [Partner technology: Keenable, Creem, Claude, Verda](#4-partner-technology)
5. [Business model](#5-business-model)
6. [Repository layout](#6-repository-layout)
7. [Run it locally](#7-run-it-locally)
8. [API overview](#8-api-overview)
9. [Data contracts](#9-data-contracts)
10. [Testing](#10-testing)
11. [What is real and what is not yet](#11-what-is-real-and-what-is-not-yet)
12. [Roadmap](#12-roadmap)
13. [Credits](#13-credits)

---

## 1. Why we built this

- **AI in biomedicine is moving fast.** Models can read papers and design experiments in seconds.
- **The lab can't keep up.** Experiments are still pipetted by hand, and every lab runs a protocol a little differently.
- **Lab automation is hard to set up.** Turning a protocol written for people into exact volumes, well positions,
  robot moves and a hardware list takes an automation engineer most small labs don't have.

**Why qPCR first:** almost every molecular biology lab runs it; it is repetitive pipetting into a 96-well plate;
and pipetting errors show up directly in the standard curve. Everyone knows it, and accuracy matters.

> **PCR in one sentence:** PCR is a DNA photocopier that copies one chosen piece of DNA billions of times;
> **q**PCR watches the copies light up in real time to measure how much DNA there was to start with.

## 2. What Kone does

| Step | What the user sees | What happens |
| --- | --- | --- |
| **1. Find** | Types a request or drops in a paper | Claude writes up to three searches, **Keenable** runs them, code ranks the pages |
| **2. Read** | The protocol, written out step by step, a quote under every number | Keenable reads the page; Claude extracts the qPCR set-up with a quote per number; `evidence.py` keeps a number only if its quote is on the page |
| **3. Plan** | A plate map and every transfer | Plain code (no AI) builds the dilution series, master mix and template transfers for one 96-well plate |
| **4. Shortlist** | One card per product: pipette, pipetting robot, qPCR machine, bench arm | Keenable searches; Claude reads the specs with quotes; code checks the quotes and compares only confirmed numbers with the plan |
| **5. Robot run** | A pipetting head running the plan, live; sliders for rack offset, pipette error and robot repeatability | MuJoCo simulates the head; the page replays each aspirate and dispense and shows the final concentration of each standard |
| **6. Pack** | Buy the Protocol Pack | The protocol and shortlist are fingerprinted (sha256); the fingerprint goes into the **Creem** checkout; the download is built only if nothing changed |

There is also a **3D studio** (`/studio/...`): a prompt-to-simulation bench editor with an SO-101-class arm,
labware with real dimensions found through Keenable, practice runs (RL) and a test report.

## 3. How it works

```
 Prompt / link / paper (PDF read in the browser)
            │
            ▼
 ┌──────────────────┐   searches   ┌───────────┐
 │ Claude           │ ───────────▶ │ Keenable  │  web search + page as text
 │ (writes searches,│ ◀─────────── │           │
 │  reads protocol) │   pages      └───────────┘
 └────────┬─────────┘
          │ protocol/v1 (every number + quote)
          ▼
 ┌──────────────────┐  quote not on page → number greyed, never used
 │ evidence check   │
 └────────┬─────────┘
          ▼
 ┌──────────────────┐        ┌──────────────────────────┐
 │ plan.py (code)   │ ─────▶ │ MuJoCo pipette_cell.py   │ → pipetting_run/v1
 │ plate map,       │        │ (rack offset, pipette    │
 │ transfers        │        │  error, repeatability)   │
 └────────┬─────────┘        └──────────────────────────┘
          ▼
 ┌──────────────────┐   Keenable + Claude + quote check
 │ hardware.py      │   → hardware_shortlist/v1
 └────────┬─────────┘
          ▼
 ┌──────────────────┐   sha256 fingerprint in metadata
 │ Protocol Pack    │ ─────────────────────────────────▶ Creem checkout
 └──────────────────┘
```

**Design rule:** the AI only *reads and quotes*. Anything that decides volumes, wells or pass/fail is ordinary code.

## 4. Partner technology

### Keenable — grounding everything in real pages
| Where | What Keenable does |
| --- | --- |
| Protocol search | Runs the searches Claude writes and returns ranked pages |
| Protocol reading | Returns the page as clean text so Claude can quote it and we can check the quote |
| Hardware shortlist | Finds real products (e.g. Opentrons Flex, OT-2, Eppendorf Research plus, QuantStudio 5, UR3e) and their spec pages |
| Labware | Finds published sizes of plates, racks and tubes for the 3D bench (`labware_spec/v1`, with source URL and date) |
| Robot Pack | Supplier pages, prices and datasheets for the parts list |

Code: `services/api/kone_api/integrations/keenable.py`, `wetlab/sources.py`, `wetlab/hardware.py`, `labware.py`, `bom.py`.

### Creem — checkout and merchant of record
| Product | Price | When |
| --- | --- | --- |
| Protocol Pack | €19 | Plan + shortlist + sources, fingerprinted |
| Robot Pack | €49 | Only once the bench passed its simulation tests |
| Layout change credits (3) | €29 | Re-test after a change |
| Training run | per checkout | Compute fee before practice runs (est. GPU minutes × rate × markup; free on a cache hit) |
| Training result | per checkout | Only for a passed test report, grows with the score above the pass mark |

Code: `integrations/creem.py`, `jobs/pricing.py` (the only place prices are set), `jobs/orders.py`, `wetlab/orders.py`.
A `creem_test_` key uses Creem's sandbox automatically.

### Claude (Anthropic)
Writes the searches, reads protocols and spec pages into JSON with quotes, and edits the bench brief from chat.
Default model: `claude-haiku-5-5` (`LLM_MODEL`).

### Verda — GPU compute
Practice runs (PPO) on rented GPU instances, reached over an SSH tunnel and deleted after idle time.

## 5. Business model

Kone sells **results, not GPU minutes**: a checked plan, a proven run, a robot that passed its test.
Our cost (search, LLM, GPU) falls as runs and configurations are reused; prices stay tied to the value delivered.
The training result fee is only charged when the robot passes.

## 6. Repository layout

```
apps/web/                 Astro + React + Tailwind website (no secrets)
  src/pages/              index (landing), protocol (qPCR flow), studio/[simId]/[...stage]
  src/components/wetlab/  ProtocolFlow, ProtocolStage, RunStage, ProtocolPack
  src/components/studio/  3D studio: LiveViewport (three.js), ChatPanel, AssetMenu, Training, Test, Summary
services/api/kone_api/    FastAPI backend, the only holder of keys
  wetlab/                 sources, protocol, evidence, plan, hardware, orders
  integrations/           anthropic, keenable, creem, verda
  jobs/                   pricing, orders, pack
  routes/                 brief, simulations, assets, billing, jobs, training, wetlab
sim/kone_sim/             MuJoCo: scene compiler, live station, pipette_cell, labware_gen, RL training
contracts/                one example JSON per data contract
scripts/                  regenerate examples, fetch robot models
```

## 7. Run it locally

Requirements: Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 24, `make`.

```bash
cp .env.example .env      # add ANTHROPIC_API_KEY, KEENABLE_API_KEY, CREEM_API_KEY=creem_test_...
make install              # uv sync --all-packages + npm ci
make sim                  # sim server      :8100
make api                  # backend         :8000
make web                  # website         http://localhost:4321  (use localhost, not 127.0.0.1)
```

Then open `http://localhost:4321/protocol` and pick the **saved qPCR example**, or type a request.

| Env var | Purpose |
| --- | --- |
| `ANTHROPIC_API_KEY` | Claude |
| `KEENABLE_API_KEY` | Keenable search and page reads |
| `CREEM_API_KEY` | `creem_test_...` = sandbox; any other key is **live and charges cards** |
| `PAYWALL_BYPASS=1` | Adds "Skip payment (demo)" to paywalls. Demos only |
| `GPU_PROVIDER` | `local` (default) or `verda` |
| `LLM_MODEL` | Default `claude-haiku-5-5` |

Keys can also live in `.venv/api.yml` (`creem`, `keenable`, `claude`).

## 8. API overview

| Method | Path | What it does |
| --- | --- | --- |
| POST | `/api/protocol/find` | Request → searches → ranked protocol pages |
| POST | `/api/protocol/read` | Page or pasted text → `protocol/v1` with checked quotes |
| POST | `/api/protocol/{id}/hardware` | Sourced shortlist for one category |
| POST | `/api/protocol/{id}/simulate` | Runs the plan in MuJoCo → `pipetting_run/v1` |
| POST | `/api/protocol/{id}/quote` | Fingerprint + price for the Protocol Pack |
| GET | `/api/labware/search?q=` | Keenable labware search → `labware_spec/v1` tiles |
| POST | `/api/scene/{id}/labware` | Put labware on the 3D bench |
| GET/POST | `/api/training/access`, `/api/training/checkout` | Training paywall and Creem checkout |

## 9. Data contracts

Examples in `contracts/`. Key ones: `protocol.example.json` (a real saved qPCR read of Sigma-Aldrich's
efficiency protocol), `hardware_shortlist.example.json`, `labware_spec.example.json`, `scene.example.json`,
`quote.example.json`. Units are SI, z up, quaternions `[w, x, y, z]`, money in EUR cents.

## 10. Testing

```bash
make test     # pytest: scene compiler, IK, sim contracts, pipette cell, labware, pricing, paywall, Creem signatures
make check    # tests + TypeScript + Astro build
```
Tests never call Claude, Keenable, Creem or Verda.

## 11. What is real and what is not yet

**Real:** protocol search and reading through Keenable + Claude with quote checking; the plate plan; the MuJoCo
pipetting run with disturbances; the sourced hardware shortlist; labware sizes from the web in the 3D bench;
Creem products and checkout code; RL practice runs on local or Verda GPUs.

**Not yet:**
- The pipetting simulation is a three-axis head, not the arm. The 3D studio arm moves labware but doesn't pipette.
  Liquid is bookkeeping; the controller is scripted, no policy is trained on the pipetting cell yet.
- The protocol reader only understands qPCR, one 96-well plate with a standard curve.
- The Protocol Pack has only been bought with the simulated payment; no real Creem checkout has been made for it.
- Hardware cards show a drawing of the device type, not a product photo.
- Scanned PDFs (no text layer) can't be read.
- "Effect on your last standard" is our calculation from the maker's stated error, not a measurement.

## 12. Roadmap

1. Train a pipetting policy and run it on the SO-101-class arm in the 3D studio
2. More protocols: ELISA, cell culture passaging, sample prep
3. Export to existing liquid handlers (e.g. Opentrons protocol files)
4. Real hardware pilot with a partner lab

## 13. Credits

Third-party code, models, data and services are listed in [CREDITS.md](CREDITS.md)
(MuJoCo, MuJoCo Menagerie, three.js, Astro, FastAPI, Stable-Baselines3, Keenable, Creem, Claude, Verda, PDF.js,
Opentrons labware definitions, ANSI/SLAS microplate standards and more).
