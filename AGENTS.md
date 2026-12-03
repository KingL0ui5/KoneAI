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
  labware.py             labware search: Keenable pages -> labware_spec/v1 -> asset-menu tiles
  labware_parse.py       regex reader of dimensions in page text
  labware_defaults.py    standard sizes for nine labware items, each with its source page
  jobs/                  pricing.py (the only place prices are set), orders.py (payment -> job), pack.py (zip)
  routes/                brief, simulations, assets, billing, jobs
sim/kone_sim/        scene.py (brief -> scene/v1 -> MJCF, the one scene compiler), station.py (live sim, scripted
                     controller, validation), server.py (WebSocket sim server), plus RL training templates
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
- Labware on the bench is scenery for the robot: it neither handles it nor avoids it. Rebuilding the scene from the
  brief (a chat edit, `POST /api/scene`) drops the labware, as it drops a saved layout.
- The labware text parser is regex-based and can misread a page; sizes are shown with their source so they can be
  checked. A few catalogue defaults are our own typical figures (see the comments in `labware_defaults.py`).

## Testing notes

- `uv run pytest` covers the scene compiler, IK, sim contracts, controller episodes, the rule parser, pricing gates,
  the training paywall, Creem signatures and labware (`services/api/tests/test_labware.py`, `test_labware_parse.py`,
  `test_labware_defaults.py`, `sim/tests/test_labware_gen.py`). Tests never call Claude, Keenable or Creem.
- Browser checks so far were Playwright scripts driving the site headlessly (not in the repo).
- On a Mac shell without `DISPLAY`, `kone_sim/__init__.py` sets `MUJOCO_GL=egl` and the import fails; run
  `MUJOCO_GL=cgl uv run pytest`.
- Never use `pkill -f` with a pattern that also appears in your own command line.
