# Kone — Demo Story & Script (qPCR)

Target length: **3 minutes** of talking + live demo, then about 1 minute of Q&A buffer.
One person talks, one person drives the laptop. Rehearse it twice with a timer.

---

## 0. The plan for making the demo look good

| Do | Why |
| --- | --- |
| **Open with one problem, not a list of features** | Judges remember one story: "a paper protocol becomes a robot run". |
| **Run the live flow once, start to finish, on the saved qPCR example** | The saved example (`contracts/protocol.example.json`) is a real Keenable + Claude run, so it can't break on stage. |
| **Show the "receipts" moment** | The quote under every number (green = checked, grey = not confirmed) is our most original feature. Hover over one and pause. |
| **Use one big number per screen** | "7 standards, 96 wells, every transfer checked." Say less, point more. |
| **Pre-load every tab** | Landing page, `/protocol` (finished), studio, Creem checkout in test mode. Switch tabs; don't wait for loading. |
| **Record a backup video** | Record the full flow once (OBS / Win+G). If the Wi-Fi dies, play the video and keep talking. |
| **Be honest about limits in one line** | "The pipetting head is simulated, the arm in the studio moves labware; a trained pipetting policy is next." Judges trust a team that knows where its edges are. |

### Pre-demo checklist (15 minutes before)

- [ ] `make sim`, `make api`, `make web` running; open `http://localhost:4321` (localhost, not 127.0.0.1)
- [ ] `.env`: `CREEM_API_KEY=creem_test_...` (**a test key, never the live one on stage**) and `PAYWALL_BYPASS=1`
- [ ] `ANTHROPIC_API_KEY` and `KEENABLE_API_KEY` set; one test search done so the caches are warm
- [ ] Browser at 110–125% zoom, notifications off, bookmarks bar hidden, dark room → light theme
- [ ] Tabs open in order: ① landing ② `/protocol` with the qPCR example ③ studio 3D ④ Creem test checkout
- [ ] A paper PDF with a text layer on the desktop, ready to drag in (scanned PDFs can't be read)
- [ ] Backup video on the desktop

---

## 1. The story (what we say, in plain words)

### Why now
AI is moving fast into biomedicine. Models can now read papers, design experiments and suggest what to try next.
But the experiments still happen at the bench, by hand. A scientist with a pipette is the bottleneck,
and every lab does the same steps a little differently. **AI can think faster than the lab can move.**

### Why lab automation
Robots for labs exist, but setting one up is slow and expensive: someone has to turn a protocol written for
people into exact volumes, well positions and robot moves, then pick hardware that is good enough for it.
Most small labs never get there.

### Why qPCR
qPCR is one of the most common protocols in biotech. Nearly every molecular biology lab runs it, it is
repetitive pipetting into a 96-well plate, and small pipetting errors show up directly in the results.
That makes it the perfect first demo: everyone knows it, and accuracy matters.

> **PCR in one sentence:** PCR is a DNA photocopier: it copies one chosen piece of DNA billions of times,
> and **q**PCR watches the copies light up in real time to measure how much DNA was there to start with.

### What Kone does
**Give Kone a protocol — a sentence, a link or a paper — and it hands back a robot-ready plan, proven in simulation, with the hardware to run it.**

1. **Find** — Claude turns your request into searches, **Keenable** searches the web and finds the protocol.
2. **Read** — Keenable reads the page, Claude pulls out every volume, temperature and cycle, **with a quote from the source for each number**. Our code checks the quote is really on the page. If it isn't, the number turns grey and never reaches the robot.
3. **Plan** — plain code (not AI) builds the plate map and every pipetting transfer: the dilution series, the master mix, the template.
4. **Shortlist** — Keenable finds real pipettes, pipetting robots, qPCR machines and arms; we compare **only confirmed specs** against what the plan needs.
5. **Robot run** — a MuJoCo simulation runs the whole plan. You can disturb it: move the tube rack a few millimetres, pick a less accurate pipette, and watch what it does to your last standard.
6. **Pack** — buy the Protocol Pack through **Creem**: the plan, the shortlist and the source behind every number, fingerprinted so what you pay for is exactly what you saw.

### Keenable — our eyes on the web
Without search, an AI makes numbers up. Keenable is how Kone **grounds everything in real pages**:
- finds the protocol (from a sentence)
- reads the page as clean text so Claude can quote it
- finds real hardware and reads makers' spec pages
- finds labware sizes (96-well plate, tube racks) for the 3D bench

Every number on screen links back to the page Keenable found, with the date. **No source, no number.**

### Creem — how we get paid
Kone sells **results, not GPU minutes**. Creem is our checkout and merchant of record (it handles tax):
- **Protocol Pack — €19**: your robot-ready plan + shortlist + sources
- **Robot Pack — €49**: parts list, build steps, robot model and test report for the bench arm
- **Training run / Training result**: a compute fee before practice runs, and a result fee charged **only if the robot passes its test**, and only by how much it beats the pass mark

The fingerprint (sha256) of the protocol and shortlist goes into the Creem checkout, so the download is only built
if nothing changed after the price was given.

### The bigger picture
qPCR is the first protocol. The same loop — **read → plan → simulate → buy** — works for ELISA, cell culture,
sample prep. Kone is the bridge between AI that designs experiments and robots that run them.

---

## 2. The script (timed)

**[0:00 — Hook] Slide or landing page**

> "AI can now read every paper and design an experiment in seconds. But someone still has to stand at a bench
> and pipette it by hand. AI thinks faster than the lab can move. We built Kone to close that gap."

**[0:20 — Why qPCR] Landing page**

> "We start with qPCR, the most common protocol in biotech. PCR is a DNA photocopier, and qPCR measures the
> copies as they're made, so you know how much DNA you had. It's hundreds of tiny pipetting steps into a
> 96-well plate, and one bad step ruins the curve. Perfect job for a robot, if setting up the robot weren't so hard."

**[0:40 — Input] Type in the prompt box (or drag a paper in)**

Type: `qPCR efficiency test with a 7-point standard curve, SYBR Green`

> "I just say what I want. Or I drop in a paper. Claude writes the searches, Keenable searches the web
> and finds a real protocol — here, Sigma-Aldrich's qPCR efficiency protocol."

**[1:00 — The receipts moment] Protocol stage. Hover over a number.**

> "Here's the part we're proudest of. Every number — 20 microlitre reaction, 95 degrees, 40 cycles —
> has a quote from the source under it. Our code checks that the quote is really on the page. Green means checked.
> This grey one? The paper never said how many replicates, so it's grey and it **never reaches the robot**.
> No source, no number. That's how you trust AI in a lab."

**[1:30 — Robot run] Run stage. Press run.**

> "Now plain code, not AI, turns it into a plate map and every transfer: dilution series, master mix, template.
> And we run the whole thing in a physics simulation."

While it runs:

> "Watch: I move the tube rack 3 millimetres and pick a cheaper pipette... and you can see exactly what it
> does to the last standard. You find the problem in simulation, not after a week of failed plates."

(Optional, 10 s: switch to tab ③) "And here's the same bench in 3D with a robot arm and real labware sizes Keenable found."

**[2:10 — Hardware] Hardware stage**

> "Which hardware is good enough? Keenable finds real products — Opentrons, Eppendorf, QuantStudio —
> and reads their spec pages. We only compare numbers we could confirm against what your plan needs."

**[2:30 — Pack + Creem] Pack stage → checkout (test mode)**

> "Finally, the Protocol Pack: the plan, the hardware list and the source behind every number. Paid through Creem.
> We fingerprint everything you saw, so you get exactly that. And our business model is simple:
> we charge for results — the training result fee is only charged when the robot passes its test."

**[2:50 — Close]**

> "Kone: from a paper to a proven robot run in minutes. qPCR today; ELISA, cell culture and sample prep next.
> AI designs the experiment — Kone gets it onto the robot. Thank you."

---

## 3. Q&A cheat sheet

| Question | Answer |
| --- | --- |
| Is this a real robot? | Not yet. It's a MuJoCo simulation of a three-axis pipetting head running the full plan; the 3D studio arm moves labware but doesn't pipette yet. Next step: a trained pipetting policy and a real arm. |
| How do you stop the AI making things up? | Claude must quote the source for every number; code checks the quote is on the page and the number is in the quote. Unconfirmed numbers are grey and excluded. The plan itself is plain code, not AI. |
| Why Keenable? | Fast web search built for agents and pages as clean text, so every number can be quoted and checked. It powers protocol search, hardware specs and labware sizes. |
| Why Creem? | Checkout + merchant of record (tax handled), custom prices per checkout for result-based pricing, metadata for our fingerprint. |
| Has anyone paid? | The Protocol Pack has only been bought with the simulated payment so far; the Creem flow is wired but not exercised with a real payment. |
| Other protocols? | The reader only understands qPCR today, one 96-well plate with a standard curve. The loop is generic; each new protocol needs a reader and a planner. |
| Who's the customer? | Small and mid-size labs, CROs and startups who want automation but can't afford an automation engineer. |
| What's the "effect on your last standard"? | Our own calculation from the maker's stated error, not a measurement. |
