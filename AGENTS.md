# KoneAI / Robot Policy Studio

A small warehouse describes what it packs, watches a robot arm pack those items in a simulated copy of its packing
station, and buys a Robot Pack (parts list, build steps, test report). Product context:
`context/Hackathon Team Context Robot Policy Studio.md`. Contracts with examples: `contracts/`.

## Layout

```
apps/web/            Astro + React + Tailwind website (landing page, /studio/[simId]/[...stage]). Holds no secrets.
  src/lib/api.ts       typed client for the backend; src/lib/sim.ts: sim server wire types; src/lib/stages.ts: the stages
  src/components/studio/  Studio (flow), LiveViewport (three.js), Panels (cards), ChatPanel (copilot)
services/api/kone_api/  FastAPI backend, the only holder of keys
  config.py store.py     settings + keys; JSON-file store (artifacts/store.json)
  llm/                   prompts, prompt -> brief (Claude, rule parser fallback), chat edits to the brief
  integrations/          anthropic.py, keenable.py, creem.py (one module per outside service)
  bom.py sim_client.py   Keenable-sourced parts list + motor check; calls to the sim server
  jobs/                  pricing.py (the only place prices are set), orders.py (payment -> job), pack.py (zip)
  routes/                brief, simulations, assets, billing, jobs, wetlab
  wetlab/                the protocol flow: sources.py (find a protocol: Claude writes the searches, Keenable runs them),
                         protocol.py (Claude reads the page into protocol/v1), evidence.py (the quote check), plan.py
                         (plate map and transfers, plain code), hardware.py (sourced shortlist), orders.py (Protocol Pack)
sim/kone_sim/        scene.py (brief -> scene/v1 -> MJCF, the one scene compiler), station.py (live sim, scripted
                     controller, validation), server.py (WebSocket sim server), plus RL training templates
                     pipette_cell.py (protocol flow: a three-axis pipetting head runs the plan's transfers, scripted)
contracts/           one example JSON per contract; scripts/make_contract_examples.py regenerates the offline ones
```

## Studio stages

`/studio/<id>` Environment, `/train` Training, `/live` Inference, `/pack` Summary (one `Studio` component, stage in the URL).
There are no stage tabs: each screen has one forward button. The landing page and studio use a clinical wet-lab look
(tokens in `src/styles/global.css`: `paper`, `ink`, `line`, `accent` teal, `mint`, `aqua`, `sky`, `ice`).

- Environment: the prompt from the landing page builds the environment straight away (brief -> scene, no confirm
  step), then an "edit" sim session (`StationSim(controller=False)`) with the arm parked. Full-screen viewport, a chat
  bar docked at the bottom (`ChatPanel.tsx`: first message builds, later messages edit the brief and rebuild), and
  `AssetMenu.tsx`, a drag-out asset menu. Leaving the stage saves dragged poses (`POST /api/scene/{id}/layout`).
- Training: `PracticeStage.tsx` draws TensorBoard-style scalar charts from `src/lib/training.ts`.
- Test: a "live" session plus `TestPanel.tsx` (scenarios from the brief, the real test report, added and suggested
  test cases, feedback via `POST /api/scene/{id}/feedback`, and a "retrain" button that returns to Training).
- Summary: `SummaryStage.tsx` with the test report, Robot Pack (parts, motor check, download) and checkout.
- The test suite starts when the customer leaves Environment, not on every build.
- Training paywall, two parts, both per scene id (the studio link is the key; accounts are only recorded):
  the compute fee (before training; est. GPU minutes x `GPU_CENTS_PER_MINUTE` x `COMPUTE_MARKUP`, free on a cache hit)
  opens Training; the result fee (only for a passed test report; grows with the points above the pass marks, between
  `RESULT_FEE_MIN` and `RESULT_FEE_MAX`) opens the "live" session. Amounts are calculated in `jobs/pricing.py`
  (placeholder figures) and sent to Creem as `custom_price` on the "Training run" / "Training result" products.
  `GET /api/training/access` (prices, what is paid; also asks Creem about unsettled checkouts),
  `POST /api/training/checkout {part}` (reuses an open checkout for 20 minutes),
  `GET /api/dev/pay-training/{scene_id}` (simulated, only without a Creem key). Creem returns land on
  `/train?training=1` or `/live?result=1`. `POST /api/session` mode "live" is 402 until the result fee is paid.
  Unlocks live in `store["training"][scene_id][part]`, written only by `jobs/orders.py::unlock_training`.
  The Robot Pack (EUR 49) is still a separate purchase.

### Placeholders in the website (labelled as such in the UI; each has one integration point)

- `src/lib/assets.ts`: the asset catalogue, `suggestAssets` (stands in for the LLM) and `searchAssets` (stands in for
  Keenable). Assets dropped from the menu are 2D tokens over the viewport; they are not in the simulation.
- `src/lib/training.ts`: `startTraining` emits synthetic curves in TensorBoard's `[wall_time, step, value]` format
  with SB3 PPO tag names. Replace its body with polling of TensorBoard's scalars endpoint; set
  `PUBLIC_TENSORBOARD_URL` to show the "Open TensorBoard" link.
- `src/lib/scenarios.ts`: `draftTestCases` stands in for the LLM; added cases are kept in localStorage and never run.
- The sim is still the packing station (tote, carton); the wet-lab scene is being built separately.

## Run

```bash
make install     # uv sync --all-packages (one .venv in the repo root) + npm ci in apps/web
make sim         # sim server, :8100
make api         # backend, :8000
make web         # website, http://localhost:4321  (use localhost, not 127.0.0.1)
make check       # pytest + tsc + astro build
```

Node 24 is expected on PATH for `apps/web`.

## Keys and money

- Keys are read from `.venv/api.yml` (`creem`, `keenable`, `claude`) or from a `.env` file / real environment
  variables (see `.env.example`). `.venv/api.yml` lives inside the virtualenv directory: `uv sync` keeps it, but
  deleting or recreating `.venv` (`rm -rf .venv`, `uv venv --clear`) deletes the keys. Back the file up first.
- The Creem key currently in use is a LIVE key: every checkout charges a real card. A `creem_test_` key switches
  to Creem's sandbox automatically. Two products exist in the live store (Robot Pack €49, Layout change credits €29);
  their ids are cached in `artifacts/store.json`. Two more, Training run and Training result, are created in the
  Creem store by `ensure_products` on their first checkout; their real amounts are sent per checkout.
- Money is EUR cents everywhere (Creem sells in EUR or USD only).
- Claude model: `LLM_MODEL` (default `claude-haiku-5-5`).

## Conventions

- SI units, z up, quaternions `[w, x, y, z]`; only `LiveViewport.tsx` converts to three.js.
- The agent only fills in `warehouse_brief/v1`; our code checks item limits and builds the scene.
- A Robot Pack can only be bought for a scene whose validation report passed (`jobs/orders.py::new_job`).
- Customer-facing copy: "your robot's brain", "practice runs", "test report"; never "safety certificate".
- Add third-party code, models and services to `CREDITS.md` as you add them.

## Protocol flow (`/protocol`)

One page built like the studio: `components/wetlab/ProtocolFlow.tsx` holds the state and the first screen (the
landing page's prompt box), then one screen per stage with one forward button, reusing `Card` and `Button` from
`studio/Panels.tsx`: `ProtocolStage.tsx` (the protocol written out step by step from the checked numbers, with the
plate map), `RunStage.tsx` (robot run on the left, live pipeline and protocol on the right),
`HardwareStage.tsx` (one card per product) and `PackStage.tsx` (laid out like `SummaryStage`). Client in
`src/lib/wetlab.ts`. It is separate from the studio stages.

A dropped paper is read in the browser (`src/lib/paper.ts`): pdf.js is loaded from the jsDelivr CDN on first use, a long
paper is cut to its first page plus the pages that talk most about the PCR set-up, and the text goes to
`POST /api/protocol/read` as `text` with the file name as `title`. The file itself is never uploaded.

1. Find: `POST /api/protocol/find`. Claude turns the request into up to three searches, Keenable runs them, code ranks
   the pages. A link or pasted protocol text skips the search.
2. Read: `POST /api/protocol/read`. Keenable reads the page as text, Claude records the qPCR set-up with a quote for
   every number, and `evidence.py` keeps a number only if its quote is in the source and the number is readable in the
   quote. Unconfirmed values are shown grey and never reach the plan; `plan.py` then states each default it used.
3. Shortlist: `POST /api/protocol/{id}/hardware` per category (pipette, pipetting robot, qPCR machine, bench arm).
   Keenable searches, Claude picks products named in the results and reads their specs with quotes, code checks each
   quote on its page, and `hardware.fit` compares only confirmed numbers with what the plan needs. Cached for six hours.
4. Robot run: `POST /api/protocol/{id}/simulate` runs the plan in `kone_sim/pipette_cell.py`; `phases` picks the
   parts (the page sends all three: dilution series, master mix, template; without it only the dilution series runs)
   (MuJoCo, built from simple shapes, scripted controller) and returns `pipetting_run/v1`: the head's path, where the
   tip end really was at every aspirate and dispense, and the concentration each standard ends up with. The page
   (`components/wetlab/RunStage.tsx`) replays it from above and shows each transfer live in the pipeline panel. Inputs: a rack misplaced by some millimetres, a pipette's
   volume error and a robot's repeatability (the page offers only figures confirmed in the shortlist).
5. Pack: `POST /api/protocol/{id}/quote` fingerprints (sha256) the protocol and shortlist exactly as shown. The
   fingerprint is in the Creem checkout metadata, the order id is the Creem `request_id`, and the paid download is only
   built if the stored documents still match the fingerprint. Figures older than a day must be searched again first.

`contracts/protocol.example.json` and `contracts/hardware_shortlist.example.json` are a real saved run (the page's
"saved qPCR example"); `scripts/make_wetlab_example.py` regenerates them and calls Keenable and Claude.

The "effect on your last standard" row is our own calculation from the maker's stated error (`plan.dilution_error`),
not a measurement. The robot arm rule (repeatability within 1 mm) is our own margin.

## Known gaps (do not present these as done)

- The pipetting simulation is a three-axis head, not the SO-101 arm. The run screen's "3D arm studio" view is the
  studio itself in an iframe, opened with a fixed prompt (a 96-well plate and a tube rack): the arm there moves the
  labware, it does not pipette, and it needs the sim server. MuJoCo simulates the head's motion only; liquid is bookkeeping, nothing collides, and
  volume errors are applied in the worst direction. The controller is scripted; no policy is trained on this cell yet.
  The head settles before it pipettes, so its speed does not change the result; a misplaced rack and volume error do.
- The hardware cards show a drawing of the kind of device, not a photo of the product: Keenable returns page text
  only, and we do not scrape makers' sites for images.
- A scanned paper (no text layer) cannot be read, and a paper needs an internet connection the first time (pdf.js CDN).
- The Protocol Pack has only been bought with the simulated payment; no Creem test or live checkout was made for it.
- The protocol reader only understands qPCR set-ups, and the plan always lays out one 96-well plate with a standard curve.

- Training shows synthetic metrics only, and feedback and added test cases from the Test stage are only stored.
- Items cannot be added or removed in the Environment stage, and the tote and robot base cannot be moved.
- No trained policy: the robot is driven by the scripted controller in `station.py`; nothing runs on Verda yet.
- Grasping uses a weld constraint ("grasp assist"); finger grip is not simulated.
- The path after a real Creem payment (signed return, webhook, credit grant) has not been exercised.
- The paid training is still a placeholder (synthetic curves, scripted controller afterwards; the result fee is
  therefore priced on the scripted controller's test report and no GPU time is actually used), and its Creem path
  (checkout, signed return, lookup, webhook) has not been exercised with a real payment.
- No STL files, calibration wizard or ONNX export in the Robot Pack.
- `DeploymentDemo` (a lab-bench animation) and `PlatformTabs` on the landing page are illustrative, not real deployments.

## Testing notes

- `uv run pytest` covers the scene compiler, IK, sim contracts, controller episodes, the rule parser, pricing gates,
  the training paywall and Creem signatures. Tests never call Claude, Keenable or Creem.
- Browser checks so far were Playwright scripts driving the site headlessly (not in the repo).
- On a Mac shell without `DISPLAY`, `kone_sim/__init__.py` sets `MUJOCO_GL=egl` and the import fails; run
  `MUJOCO_GL=cgl uv run pytest`.
- Never use `pkill -f` with a pattern that also appears in your own command line.
