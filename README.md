<div align="center">

<img src="apps/web/public/favicon.svg" width="80" alt="Kone logo" />

# Kone

### Lab automation for every lab.

**Give Kone a protocol: a sentence, a link or a paper.**<br/>
**Get back a checked protocol, a robot-ready pipetting plan and a simulated run you can watch.**<br/>
*Every number cites its source.*

<br/>

[![Watch the demo](https://img.shields.io/badge/%E2%96%B6%20Watch%20the%20demo-YouTube-ff0000?style=for-the-badge&logo=youtube&logoColor=white)](https://youtu.be/Uora9mL_StQ)

![Keenable](https://img.shields.io/badge/web%20search-Keenable-2563eb?style=for-the-badge)
![Creem](https://img.shields.io/badge/payments-Creem-111827?style=for-the-badge)
![Verda](https://img.shields.io/badge/GPUs-Verda-16a34a?style=for-the-badge)
![Claude](https://img.shields.io/badge/reads%20%26%20quotes-Claude-d97757?style=for-the-badge)
![MuJoCo](https://img.shields.io/badge/physics-MuJoCo%20%2B%20Warp-0f766e?style=for-the-badge)

[**Demo**](https://youtu.be/Uora9mL_StQ) · [**The need**](#-the-need) · [**The product**](#-the-product-in-six-steps) · [**How it works**](#%EF%B8%8F-how-it-works) · [**Where we are**](#-where-we-are) · [**Pricing**](#-pricing) · [**Team**](#-team) · [**Quick start**](#-quick-start)

<br/>

<img src="docs/images/studio.png" width="900" alt="Kone 3D lab studio: a robot arm on a bench with a 96-well plate and a tube rack, in a simulated wet lab" />

<sub>The interactive lab: a robot arm, a 96-well plate and a tube rack, each sized from a published spec that Keenable found.</sub>

</div>

---

## 🧪 The need

Lab protocols are rarely standardised. In the wet lab, reactions depend on timing and volume, so small differences in handling add up to different results.

<table>
<tr>
<td width="33%" align="center">

### 70%+
of researchers have failed to reproduce **another scientist's** experiment

<sub><a href="https://doi.org/10.1038/533452a">Nature survey of 1,576 researchers (Baker, 2016)</a></sub>

</td>
<td width="33%" align="center">

### 50%+
have failed to reproduce **their own**

<sub><a href="https://doi.org/10.1038/533452a">Same survey</a></sub>

</td>
<td width="33%" align="center">

### $28B / year
spent on irreproducible preclinical research, **in the US alone**

<sub><a href="https://doi.org/10.1371/journal.pbio.1002165">PLOS Biology (Freedman et al., 2015)</a></sub>

</td>
</tr>
</table>

Robots repeat a protocol the same way every time. **But lab automation is still expensive and hard to programme.** That is the gap we fill.

> **Our mission: democratise lab automation, so any lab can use a robot in the wet lab.**

---

## 🎬 The product in six steps

**▶ [Watch the 3-minute demo](https://youtu.be/Uora9mL_StQ)**

| # | Screen | What you do | What happens behind it |
|:-:|---|---|---|
| 1 | **Source** | Use the standard qPCR protocol, search for a paper, or drop your own PDF | Claude writes the searches, **Keenable** runs them; you get the top 5 pages with source, date and a preview |
| 2 | **Protocol** | Read the protocol written out step by step, a check mark beside every number | Claude records each number with a quote; our code keeps it only if the quote is really on the page |
| 3 | **Robot run** | Watch a pipetting head run every transfer; misplace the rack and see what breaks | Plain code builds the plate map and transfers; **MuJoCo** simulates the head |
| 4 | **3D simulation** | See a robot arm on your bench with the plate and tube rack; edit the lab by chatting | The scene is compiled to MuJoCo from the brief; labware sizes come from published specs |
| 5 | **Training** | Start practice runs and watch the learning curves | Reinforcement learning on a local GPU or a rented **Verda** GPU |
| 6 | **Results + Pack** | Read the robot's test report and buy the Protocol Pack | **Creem** checkout; the download is built only if it matches what you saw |

<img src="docs/images/landing.png" width="900" alt="Kone landing page: describe a bench task or attach a paper" />

<sub>Start from a sentence or attach a paper.</sub>

---

## ⚙️ How it works

```mermaid
flowchart LR
    A["📝 Sentence, link<br/>or paper"] --> B["🔎 Methodology<br/>Keenable finds it<br/>Claude quotes every number"]
    B --> C{"✅ Quote really<br/>on the page?"}
    C -- no --> X["Greyed out<br/>never reaches the robot"]
    C -- yes --> D["🧮 Global planner<br/>every well, every transfer"]
    D --> E["🏗️ Interactive lab<br/>MuJoCo assets from<br/>published specs"]
    E --> F["🤖 Training<br/>RL under real-world errors<br/>MuJoCo → MuJoCo Warp"]
    F --> G["📦 Protocol Pack<br/>paid via Creem"]
```

### 1 · Methodology, backed by science
**Keenable** searches the literature and reads the pages as clean text. **Claude** pulls out every volume, temperature and cycle, **with a quote from the source for each number**. Our code checks that the quote is really on the page. If it can't be confirmed, the number turns grey and the robot never sees it. Researchers can also paste their own methodology or drop a paper: the PDF is read in the browser and only its text is sent on.

<img src="docs/images/protocol.png" width="900" alt="Kone protocol page: a qPCR protocol step by step, a check mark beside every number" />

<sub>A real qPCR protocol found and read from the web: <b>11 of 11 numbers confirmed</b> against their source.</sub>

### 2 · Global planner
Once the methodology is set, we translate it into a robot protocol: the plate map, the dilution series, the master mix and **every pipetting transfer** (73 transfers and 39 tips for the example above). This is plain, testable code, with no AI deciding volumes or wells. Where the source says nothing, the plan states the default it used.

### 3 · Interactive environment
The lab is a real **MuJoCo** scene, built from your description. Labware is generated from sizes that Keenable finds on published spec pages, each shown with its source. You pick the arm from a library of **25+ arms** (SO-101, Franka Panda, UR5e and more; most models come from MuJoCo Menagerie), drag things around, and edit the lab by chatting.

<p align="center">
<img src="apps/web/public/robots/robotstudio_so101.png" width="120" alt="SO-101 arm" />
<img src="apps/web/public/robots/franka_emika_panda.png" width="120" alt="Franka Emika Panda" />
<img src="apps/web/public/robots/universal_robots_ur5e.png" width="120" alt="Universal Robots UR5e" />
<img src="apps/web/public/robots/ufactory_lite6.png" width="120" alt="UFactory Lite 6" />
<img src="apps/web/public/robots/kinova_gen3.png" width="120" alt="Kinova Gen3" />
<img src="apps/web/public/robots/unitree_z1.png" width="120" alt="Unitree Z1" />
</p>

### 4 · Training, and closing the sim-to-real gap
Robots fail when the simulation is too perfect. Our approach is **reinforcement learning under real-world errors**: a misplaced rack, a less accurate pipette, servo play.

- **Built:** the task runs in MuJoCo, and the trainer runs thousands of parallel copies of your bench in **MuJoCo Warp** with RSL-RL PPO (about 55,000 steps per second on a laptop RTX 4070). A parity test checks that the GPU and CPU simulators return the same observations and rewards for the same actions.
- **Built:** practice runs can rent a **Verda** GPU on demand, stream curves and video back to the browser, and delete the instance when idle.
- **Not there yet:** no policy has learned the task so far. Until one does, the robot in the demo is driven by a scripted controller. See [Where we are](#-where-we-are).

> [!IMPORTANT]
> **No source, no number.** The AI only *reads and quotes*. Anything that decides a volume, a well or a pass/fail is ordinary code.

### Why we started with qPCR
qPCR is one of the most common protocols in biotech. Almost every molecular biology lab runs it, it is repetitive pipetting into a 96-well plate, and small pipetting errors show up directly in the standard curve.

> 🧬 **PCR in one sentence:** PCR is a DNA photocopier that copies one chosen piece of DNA billions of times; **q**PCR watches the copies light up in real time to measure how much DNA there was to start with.

---

## 📍 Where we are

In **eight hours** we built the path end to end: from a sentence to a checked protocol, a robot plan, a simulated lab and a checkout. We would rather be exact about what works than oversell it.

| ✅ Working today | 🚧 Not yet |
|---|---|
| Protocol search and reading (Keenable + Claude), every number checked against its quote | Only qPCR so far: one 96-well plate with a standard curve |
| Papers dropped as PDF, read in the browser | Scanned PDFs (no text layer) can't be read |
| Plate map and every transfer, from plain code | The pipetting run uses a three-axis head with a scripted controller; liquid is tracked as numbers |
| MuJoCo pipetting run, with a misplaced rack as a disturbance | The 3D arm moves labware but doesn't pipette yet |
| 3D lab with labware sized from published specs, and 25+ arms to choose from | No policy has learned the task yet: a 5M-step run stayed at 0% success |
| RL training stack: MuJoCo, MuJoCo Warp + RSL-RL, GPU/CPU parity test | The Warp trainer supports the SO-101 arm only and hasn't run on Verda yet |
| Verda GPUs rented on demand (ran for real with the CPU trainer) | Labware on the 3D bench is scenery: the arm doesn't handle or avoid it |
| Creem checkout code for the Protocol Pack, Robot Pack and training fees | The Protocol Pack has only been bought with a simulated payment |
| A sourced hardware shortlist from the API (pipettes, pipetting robots, qPCR machines, arms) | The hardware shortlist has no screen at the moment |

Nothing here has been run on a real robot or checked at the bench.

## 🗺️ Next steps

- [ ] **Get a policy to learn the pipetting task**, then run it on the arm in the 3D lab
- [ ] **Validate one protocol on a real robot**, closing the loop from simulation to bench
- [ ] **Pilot with a handful of academic labs**, charging per protocol
- [ ] More protocols: ELISA, cell culture passaging, sample prep
- [ ] Export to existing liquid handlers (for example Opentrons protocol files)

---

## 🎯 Who it's for

| | Who | Why they need Kone |
|:-:|---|---|
| 🎓 | **Academic labs** | Repetitive wet-lab work, tight budgets, no robotics engineer |
| 🚀 | **Biotech start-ups** | Protocols that must be reproducible before they scale |
| 🏢 | **CROs and pharma R&D** | Auditable, standardised protocols at volume |

---

## 💷 Pricing

**Pay per protocol. No subscription.**

| Who | What you pay for | Price |
|---|---|---|
| **Academic labs** | Each protocol, taken from methodology to a trained, simulation-validated policy | **£25 per protocol**, with discounted credit packs (e.g. **20 protocols for £400**) |
| **Biotech start-ups** | Each protocol plus validated deployment to your robot | **£150 per deployed protocol** |
| **CROs and pharma** | Custom assets, validation and support | **Quoted per project** |

There is nothing to sign up to and nothing recurring. A lab pays only when it runs a protocol, so a single grant line or a small departmental budget covers it, with no procurement hassle. Extra revenue comes from **certified asset packs** (sold once) and **per-hardware deployment fees**.

<sub>These are pilot prices; we will validate them with the first labs. The checkout in this repository runs on <b>Creem</b>, our merchant of record, and today sells in euros: Protocol Pack €19, Robot Pack €49, three layout-change credits €29, plus a training compute fee and a result fee that is charged only when the robot passes its test report.</sub>

---

## 🏆 Why we win

- 📚 **A library that compounds.** Every protocol we run adds spec-derived, source-linked assets to our library, and trained policies as they arrive.
- 🔗 **Traceable to the science.** Every number in every protocol links back to its source page.
- 🤝 **Robot-agnostic.** The arm, the labware and the bench are all swappable, so we complement hardware makers instead of competing with them.

---

## 🤝 Built with our sponsors

<table>
<tr>
<td width="50%" valign="top">

### 🔎 Keenable: our eyes on the web
Without search, an AI makes numbers up. Keenable grounds every number in a real page:
- **Protocols:** finds them from a single sentence
- **Page reading:** clean text that Claude can quote and our code can check
- **Labware:** published plate, rack and tube sizes for the 3D lab
- **Hardware and parts:** makers' spec pages and supplier pages for the shortlist and the parts list

</td>
<td width="50%" valign="top">

### 💳 Creem: how we get paid
Checkout and merchant of record (tax handled):
- **Custom prices** per checkout for result-based fees
- A **sha256 fingerprint** of what you saw rides in the checkout metadata, and the download is built only if it still matches
- Signed returns and webhooks; a `creem_test_` key switches to the sandbox automatically

</td>
</tr>
<tr>
<td valign="top">

### ⚡ Verda: GPUs on demand
Practice runs rent a Verda GPU instance on the first run (A100 up to 8× RTX PRO 6000), deploy the simulator over SSH, stream training curves and video of the policy back to the browser, and delete the instance when idle.

</td>
<td valign="top">

### 🧠 Claude + MuJoCo
**Claude** writes the searches, reads protocols and spec pages into structured JSON with a quote for each value, and edits the lab from chat. **MuJoCo** runs the robot; **MuJoCo Warp** runs thousands of copies at once for training.

</td>
</tr>
</table>

---

## 👋 Team

Four students from **Imperial College London** and **ETH Zürich**, across synthetic biology, robotics, biomedical engineering and physics.

<table>
<tr>
<td align="center" width="25%">
<a href="https://www.linkedin.com/in/zhining-zhang-81b046252"><img src="docs/images/team/zhining.png" width="120" alt="Zhining Zhang" /></a><br/>
<b>Zhining Zhang</b><br/>
<sub>MRes Systems & Synthetic Biology, Imperial · Computational Neuroscience, ETH Zürich</sub><br/>
<a href="https://www.linkedin.com/in/zhining-zhang-81b046252">LinkedIn</a>
</td>
<td align="center" width="25%">
<a href="https://www.linkedin.com/in/lithomasyang"><img src="docs/images/team/thomas.png" width="120" alt="Thomas Li" /></a><br/>
<b>Thomas Li</b><br/>
<sub>MSc Robotics, Systems & Control, ETH Zürich</sub><br/>
<a href="https://www.linkedin.com/in/lithomasyang">LinkedIn</a>
</td>
<td align="center" width="25%">
<a href="https://www.linkedin.com/in/chanlokman"><img src="docs/images/team/lokman.png" width="120" alt="Lok Man Chan" /></a><br/>
<b>Lok Man Chan</b><br/>
<sub>MEng Bioengineering & Biomedical Engineering, Imperial</sub><br/>
<a href="https://www.linkedin.com/in/chanlokman">LinkedIn</a>
</td>
<td align="center" width="25%">
<a href="https://www.linkedin.com/in/louis-liu-40a319201"><img src="docs/images/team/louis.png" width="120" alt="Louis Liu" /></a><br/>
<b>Louis Liu</b><br/>
<sub>MSci Physics, Imperial</sub><br/>
<a href="https://www.linkedin.com/in/louis-liu-40a319201">LinkedIn</a>
</td>
</tr>
</table>

---

## 🚀 Quick start

**You need:** Python 3.12 + [uv](https://docs.astral.sh/uv/), Node 24, `make`.

```bash
cp .env.example .env    # add ANTHROPIC_API_KEY, KEENABLE_API_KEY, CREEM_API_KEY=creem_test_...
make install            # Python + web dependencies

make sim                # terminal 1 · simulation server   :8100
make api                # terminal 2 · backend             :8000
make web                # terminal 3 · website             http://localhost:4321
```

Open **http://localhost:4321/protocol** and click **Use the standard protocol**: it loads a saved qPCR example, so the protocol and the robot run work without any API key. Use `localhost`, not `127.0.0.1`.

> [!WARNING]
> A Creem key that doesn't start with `creem_test_` is **live and charges real cards**. Use a test key for demos, and `PAYWALL_BYPASS=1` to skip payment.

<details>
<summary><b>Environment variables</b></summary>

| Variable | Purpose |
|---|---|
| `ANTHROPIC_API_KEY` | Claude |
| `KEENABLE_API_KEY` | Keenable search and page reads |
| `CREEM_API_KEY` | `creem_test_...` = sandbox; anything else is live. Without a key, payments are simulated |
| `PAYWALL_BYPASS` | `1` adds "Skip payment (demo)" (demos only) |
| `LLM_MODEL` | Default `claude-haiku-5-5` |
| `GPU_PROVIDER` | `local` (default) or `verda` |

Keys can also live in `.venv/api.yml` as `creem`, `keenable`, `claude`. Full list in [`.env.example`](.env.example).

</details>

<details>
<summary><b>Repository layout</b></summary>

```
apps/web/                 Astro + React + Tailwind website (no secrets)
  src/pages/              index · protocol · studio/[simId]/[...stage]
  src/components/wetlab/  ProtocolFlow · ProtocolStage · RunStage · ProtocolPack
  src/components/studio/  3D studio: LiveViewport (three.js) · ChatPanel · AssetMenu · PracticeStage · TestPanel · SummaryStage
services/api/kone_api/    FastAPI backend, the only holder of keys
  wetlab/                 sources · protocol · evidence · plan · hardware · orders
  integrations/           anthropic · keenable · creem · verda
  jobs/                   pricing (the only place prices are set) · orders · pack
  gpu/                    GPU worker (local or Verda) · practice runs
sim/kone_sim/             MuJoCo: scene compiler · live station · pipette_cell · labware_gen · RL training · warp_env
contracts/                one example JSON per data contract
docs/images/              README screenshots
```

How the pieces fit, and the full list of known gaps: [`AGENTS.md`](AGENTS.md).

</details>

<details>
<summary><b>API</b></summary>

| Method | Path | What it does |
|---|---|---|
| `POST` | `/api/protocol/find` | Request → searches → ranked protocol pages |
| `POST` | `/api/protocol/read` | Page, paper text or pasted text → `protocol/v1` with checked quotes |
| `POST` | `/api/protocol/{id}/simulate` | Runs the plan in MuJoCo → `pipetting_run/v1` |
| `POST` | `/api/protocol/{id}/hardware` | Sourced shortlist for one category |
| `POST` | `/api/protocol/{id}/quote` | Fingerprint + price for the Protocol Pack |
| `POST` | `/api/protocol/checkout` | Quote → order and Creem checkout |
| `GET` | `/api/labware/search?q=` | Keenable labware search → `labware_spec/v1` |
| `POST` | `/api/scene/{id}/labware` | Put labware on the 3D bench |
| `GET` `POST` | `/api/training/access` · `/api/training/checkout` | Training paywall and Creem checkout |

Interactive docs at `http://localhost:8000/docs` while the backend runs.

</details>

<details>
<summary><b>Data contracts</b></summary>

Every contract has an example in [`contracts/`](contracts/). Highlights:

- [`protocol.example.json`](contracts/protocol.example.json): a real saved read of Sigma-Aldrich's qPCR efficiency protocol
- [`hardware_shortlist.example.json`](contracts/hardware_shortlist.example.json): Opentrons, Eppendorf, QuantStudio, UR3e and more
- [`labware_spec.example.json`](contracts/labware_spec.example.json): a plate size with its source page and date

Units are SI, z up, quaternions `[w, x, y, z]`, and money is in cents.

</details>

<details>
<summary><b>Tests</b></summary>

```bash
make test     # pytest: scene compiler, IK, pipette cell, protocol flow, labware, pricing, paywall, Creem signatures
make check    # tests + TypeScript + Astro build
```

Tests never call Claude, Keenable, Creem or Verda. The GPU training tests need CUDA.

</details>

---

<div align="center">

**Credits:** MuJoCo · MuJoCo Menagerie · MuJoCo Warp · three.js · Astro · FastAPI · RSL-RL · Stable-Baselines3 · PDF.js · Opentrons labware definitions · ANSI/SLAS microplate standards · Claude · Keenable · Creem · Verda<br/>
<sub>Licences and what each is used for: <a href="CREDITS.md">CREDITS.md</a></sub>

</div>
