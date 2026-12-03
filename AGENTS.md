# KoneAI / Robot Policy Studio

A small warehouse describes what it packs, watches a robot arm pack those items in a simulated copy of its packing
station, and buys a Robot Pack (parts list, build steps, test report). Product context:
`context/Hackathon Team Context Robot Policy Studio.md`. Contracts with examples: `contracts/`.

## Layout

```
apps/web/            Astro + React + Tailwind website (landing page, /studio/[simId]/[...stage]). Holds no secrets.
  src/lib/api.ts       typed client for the backend; src/lib/sim.ts: sim server wire types; src/lib/stages.ts: the stages
  src/components/studio/  Studio (flow), LiveViewport (three.js), Panels (cards), ChatPanel (copilot), PolicyPanel
services/api/kone_api/  FastAPI backend, the only holder of keys
  config.py store.py     settings + keys; JSON-file store (artifacts/store.json)
  llm/                   prompts, prompt -> brief (Claude, rule parser fallback), chat edits to the brief
  integrations/          anthropic.py, keenable.py, creem.py, verda.py (one module per outside service)
  bom.py sim_client.py   Keenable-sourced parts list + motor check; calls to the sim server
  labware.py             labware search: Keenable pages -> labware_spec/v1 -> asset-menu tiles
  labware_parse.py       regex reader of dimensions in page text
  labware_defaults.py    standard sizes for nine labware items, each with its source page
  jobs/                  pricing.py (the only place prices are set), orders.py (payment -> job), pack.py (zip)
  gpu/                   workers.py (GPU worker: local or Verda, SSH tunnel), training.py (practice runs), CLI
  routes/                brief, simulations, assets, billing, jobs, training, wetlab
  wetlab/                the protocol flow: sources.py (find a protocol: Claude writes the searches, Keenable runs them),
                         protocol.py (Claude reads the page into protocol/v1), evidence.py (the quote check), plan.py
                         (plate map and transfers, plain code), hardware.py (sourced shortlist), orders.py (Protocol Pack)
sim/kone_sim/        scene.py (brief -> scene/v1 -> MJCF, the one scene compiler), station.py (live sim, scripted
                     controller, validation), server.py (WebSocket sim server), plus RL training templates
                     (train.py), agent.py (GPU worker agent: runs, TensorBoard, MJPEG playback via play.py)
                     pipette_cell.py (protocol flow: a three-axis pipetting head runs the plan's transfers, scripted)
  labware_gen.py       labware_spec/v1 -> MJCF from primitives only (scene.py compiles labware objects with it)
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
- Real practice runs (PPO, `kone-train`) on the GPU worker: `PracticeStage.tsx` (progress, stop, live curves
  polled every 5 s from `GET /api/training/{run}/scalars`, link to the full TensorBoard) and `PolicyPanel.tsx`
  (MJPEG view of the policy, "X of 5 placed", keep / not good enough), both proxied by the backend from the worker.
- GPU practice runs (default preset `pick_place_gpu`, `trainer: rsl_rl`): `kone_sim/train_gpu.py` (rsl_rl 6 PPO,
  adaptive KL lr, empirical obs normalisation) on `kone_sim/warp_env/pick_place.py::PickPlaceWarpEnv`, thousands of
  copies of the customer's scene in MuJoCo Warp (CUDA graphs, per-world grasp weld and masses, start states from a
  reset bank built with the CPU env's own reset code, blown-up worlds reset). `num_envs: auto` sizes from GPU memory;
  `gpus: N|all` runs data-parallel under torchrun, one process per GPU (`agent.py` hands each run its own GPUs via
  `CUDA_VISIBLE_DEVICES`, queues when none are free, falls back to the CPU `pick_place` preset without CUDA). Output:
  `policy.pt` / `best/policy.pt` (TorchScript, raw obs -> action, normalisation baked in), `policy.json`,
  `policy.onnx`, `model_<it>.pt`, the website's TensorBoard tags, `progress.json`; SIGINT/SIGTERM saves and exports.
  `sim/tests/test_warp_pick_place.py` checks GPU/CPU parity (same bank states and actions -> same obs and rewards).
  ~55k env steps/s on an RTX 4070 laptop with 4096 envs.
- The practice-run task is `KonePickPlace-v0` (`sim/kone_sim/envs/pick_place.py`, preset `pick_place`): the
  customer's own scene (stored scene with the saved layout, uploaded as `assets/scene.json`, `env_kwargs.scene_file`)
  in a `StationSim(controller=False)`; pick one of `task.params.pick_objects`, place it in `place_zone`.
  `observe` (34 arm-agnostic floats, `pick_place_obs/v1`) and `apply_action` (tool dx/dy/dz at <= 0.5 m/s + gripper,
  grasp assist on an open->close transition) are shared by training and the live session; change them together
  and bump `OBS_VERSION`. A scripted oracle through `apply_action` packs 100% of seeds (`sim/tests/test_pick_place.py`).
- Inference ("live" session): `sim_client.accepted_policy` picks the scene's newest accepted `KonePickPlace-v0` run
  copied to `artifacts/runs/<run_id>/`; the sim server loads it (`kone_sim/policy.py`) and drives `StationSim` with it.
  No accepted run, a load error or a runtime error falls back to the scripted planner; manifest/state carry
  `controller`, `policy_run_id`, `policy_note`, shown as a badge in `LiveViewport` and a line in `TestPanel`.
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
  Demo bypass: `PAYWALL_BYPASS=1` (backend env / `.env`, off by default) adds a "Skip payment (demo)" button to both
  paywall cards (`POST /api/training/bypass`, method `bypass`; skipping the result fee does not need a passed report).
  Never set it where customers pay.
  The Robot Pack (EUR 49) is still a separate purchase.

### Placeholders in the website (labelled as such in the UI; each has one integration point)

- `src/lib/assets.ts`: `suggestAssets` (keyword rules, stands in for the LLM) and the robot tiles are placeholders.
  Real: `searchAssets` calls the backend, which searches through Keenable; `catalogAssets` gives the built-in Labware
  tiles their standard sizes; tiles and dropped tokens show the size, and tokens link to the source page.
  Labware gets into the simulation through `POST /api/scene/{id}/labware` (see "Labware specs"); robot tiles do not.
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

GPU worker (practice runs): `GPU_PROVIDER=local` (default) runs the worker agent on this machine.
`GPU_PROVIDER=verda` rents a Verda instance on the first practice run, deploys `sim/` to it over SSH, reaches its
agent only through an SSH tunnel, and deletes it after `GPU_IDLE_MINUTES` without work. Operate it with
`uv run python -m kone_api.gpu {balance,types,up,status,train,deploy,ssh,down,instances}` (stop the backend first:
both write `artifacts/store.json`). Finished runs are copied to `artifacts/runs/<run_id>/`.
A run with `n_envs: auto` is sized when it starts: all cores minus 4, shared by up to `GPU_MAX_PARALLEL` (default 4)
runs at once; `agent.size_for_machine` shrinks `n_steps`, grows `batch_size` and updates on CUDA from 32 envs.
Health checks hit the agent's `/ping` (20 s timeout, cached 15 s); a silent worker gets its tunnel reopened and the
agent is restarted only if its process is gone (trainers run at `nice 10` so the agent stays responsive).
Verda image names look like `24.04.cuda13.4` (`VERDA_IMAGE`), checked per instance type with a fallback to plain
Ubuntu + CUDA; the bootstrap waits for cloud-init and the apt lock. `.env` values may carry inline `# comments`.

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
- Verda: `verda_client_id` / `verda_client_secret` in `.venv/api.yml` (or `VERDA_CLIENT_ID` / `VERDA_CLIENT_SECRET`)
  and the SSH key `~/.ssh/id_ed25519_verda`. Verda bills a running *or shut down* instance until it is deleted;
  `kone_api.gpu down` and the idle reaper delete the instance and its OS volume. Check `python -m kone_api.gpu
  instances` for strays. `VERDA_INSTANCE_TYPE` defaults to `8RTXPRO6000.240V` (8x RTX PRO 6000 96 GB, 240 vCPU,
  ~€22.63/h, FIN-03); when it is not available `verda.choose_instance_type` rents the best-ranked GPU type
  (`GPU_TABLE` in `integrations/verda.py`) that costs no more per hour, never a CPU-only one (`kone_api.gpu types`
  shows the ranking). The Training page names the worker's GPU (`hardware` in `GET /api/training/status`).
  An idle machine costs ~€11 before the 30-minute reaper deletes it, and the reaper only runs while the
  backend runs (stopped backend: `kone_api.gpu down` yourself). The practice-run endpoint has no login: anyone who can reach the backend can start a run
  (capped by `GPU_MAX_ACTIVE_RUNS`, default 8).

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
A paper can also be attached (or dropped) in the landing page prompt bar (`components/landing/PromptBox.tsx`): on
submit it is read the same way and the page opens `/protocol?id=...`. A typed prompt is ignored while a paper is attached.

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

## Labware specs

- `labware_spec/v1` (`contracts/labware_spec.example.json`): `kind`, outer `size_m`, optional `grid` (rows, cols,
  `pitch_m`, hole diameter, depth), `source` (url, title, `retrieved_at`, `method`) and `confidence`. The search
  response is `contracts/labware_search.example.json`.
- Routes (`routes/assets.py`): `GET /api/labware/search?q=` (up to 4 assets; 422 on an empty `q`; `refresh=true`
  skips the cache) and `GET /api/labware/catalog` (the nine standard sizes in `labware_defaults.py`).
- `source.method` says how a spec was filled: `structured` (Keenable's schema extraction, `LABWARE_SCHEMA`), `text`
  (`labware_parse.parse_dimensions` over the page text) or `default` (the kind's standard size, used when no page
  gives a usable outer size or the lookup fails; the response then also carries `error`).
- `confidence`: `read` (size, and grid where the kind needs one, came from the page), `partial` (the page
  gave no height, so the kind's default height is used, or no grid, so `grid` is null), `default` (nothing read from
  a page).
- Pages normally come back with structured fields and the text parser is the fallback. The keyless public endpoint
  is unreliable at this: in some calls it returned page text only (`answer_error: summary_failed`), in others
  structured fields. The keyed endpoint has not been exercised for labware.
- Lookups are cached in the store's web cache through `bom.cached` under `labware:<query, lowercased>` for 6 hours
  (`bom.WEB_TTL_S`); failed lookups are not cached.
- Only dimensions and page URLs are taken from the web. No CAD or mesh files are downloaded or shipped.
- `sim/kone_sim/labware_gen.py` (`labware_mjcf`, `slot_names`, `standalone_mjcf`) builds a spec from boxes, cylinders
  and sites only. `scene_to_mjcf` calls it for every labware object.
- Labware in a scene: an object `{"instance_id": "labware_<n>", "asset_id": "labware", "pose", "params": {"spec",
  "name", "source_url"}}` standing on the table, at most 8 per scene (`scene.add_labware`, `scene.remove_labware`).
  Routes: `POST /api/scene/{id}/labware {spec, name?, source_url?, pos?: [x, y]}` (without `pos` the first free spot,
  from the far side of the table toward the robot, clear of the tote, carton, robot base and other labware; 422 for a
  bad spec, a full bench or no free space) and `POST /api/scene/{id}/labware/{instance_id}/remove`; both return the
  scene bundle as a new revision (so the test report is run again: reports go by MJCF hash).
- In the sim a piece is a loose body with collision shapes: it can be dragged and pushed (it is in the manifest's
  `draggable`, is set down upright, and `apply_layout` saves its x, y and yaw), and the manifest's `labware` map gives
  its name, kind and source page. The robot does not pack it and the controller does not plan around it: a piece put
  in the arm's way gets knocked.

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
- No policy has learned the task yet: a 5M-step GPU run on the laptop stayed at 0% success; reward and exploration
  still need tuning. The GPU path has never run on Verda or on several GPUs (torchrun path untested), and
  `PickPlaceWarpEnv` supports the built-in SO-101 arm only. The CPU path has not run at full length either (nor with a
  Menagerie arm: `sim/assets/menagerie` must be fetched before deploying). The policy keeps wrist roll at 0 (does
  not turn items to the carton's yaw). Feedback and added test cases from the
  Test stage are only stored.
- The Verda path has run for real (A100, then 8x RTX PRO 6000: training, curves and MJPEG through the backend).
  That was the CPU trainer: SB3 PPO tops out near 9k steps/s however many cores or GPUs. The GPU trainer
  (`pick_place_gpu`, MuJoCo Warp + rsl_rl) has not run there yet.
- Items cannot be added or removed in the Environment stage, and the tote and robot base cannot be moved.
- The live session uses the scripted controller until a `pick_place` practice run is accepted; the test report
  always runs on the scripted controller.
- Grasping uses a weld constraint ("grasp assist"); finger grip is not simulated.
- The path after a real Creem payment (signed return, webhook, credit grant) has not been exercised.
- The paid training is still a placeholder (synthetic curves, scripted controller afterwards; the result fee is
  therefore priced on the scripted controller's test report and no GPU time is actually used), and its Creem path
  (checkout, signed return, lookup, webhook) has not been exercised with a real payment.
- No STL files, calibration wizard or ONNX export in the Robot Pack.
- `PlatformTabs` on the landing page is illustrative, not a real deployment. `DeploymentDemo` (a lab-bench animation) is
  no longer on the page; the component file is unused.
- Labware on the bench is scenery for the robot: it neither handles it nor avoids it. Rebuilding the scene from the
  brief (a chat edit, `POST /api/scene`) drops the labware, as it drops a saved layout.
- The labware text parser is regex-based and can misread a page; sizes are shown with their source so they can be
  checked. A few catalogue defaults are our own typical figures (see the comments in `labware_defaults.py`).

## Testing notes

- `uv run pytest` covers the scene compiler, IK, sim contracts, controller episodes, the rule parser, pricing gates,
  the training paywall, Creem signatures, the Verda client (fake API) and a real tiny practice run on the local
  worker (curves and MJPEG through the proxy). Tests never call Claude, Keenable, Creem or Verda.
  the training paywall, Creem signatures and labware (`services/api/tests/test_labware.py`, `test_labware_parse.py`,
  `test_labware_defaults.py`, `sim/tests/test_labware_gen.py`). Tests never call Claude, Keenable or Creem.
- Browser checks so far were Playwright scripts driving the site headlessly (not in the repo).
- On a Mac shell without `DISPLAY`, `kone_sim/__init__.py` sets `MUJOCO_GL=egl` and the import fails; run
  `MUJOCO_GL=cgl uv run pytest`.
- Never use `pkill -f` with a pattern that also appears in your own command line.
