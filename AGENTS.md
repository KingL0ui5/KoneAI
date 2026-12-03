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
  routes/                brief, simulations, assets, billing, jobs
sim/kone_sim/        scene.py (brief -> scene/v1 -> MJCF, the one scene compiler), station.py (live sim, scripted
                     controller, validation), server.py (WebSocket sim server), plus RL training templates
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

## Robots

- The customer picks the robot in the "Your robot" card (Environment stage); `POST /api/scene` takes `robot` (an
  asset id) and keeps the scene's current robot when it is left out. The catalogue is `sim/kone_sim/robots.py`;
  the website gets the menu from the robot card, so a new robot is added in that one file.
- Roles: `table_arm` (SO-101-class arm, `StationSim`), `mobile_picker` (Stanford TidyBot, `tidybot.TidyBotSim`:
  two 0.5 m benches, scripted drive-and-pick on the grasp weld), `view_only` (Spot with arm, TALOS, G1 with hands,
  `station.HoldSim`: floating base removed, joints hold the model's keyframe pose). Build sims with `make_sim`.
- Every robot except the SO-101 is loaded unmodified from a MuJoCo Menagerie checkout at `$MENAGERIE_DIR`
  (default `~/mujoco_menagerie`), on the machines running the sim server and the backend. Without it those robots
  show as "model not installed" and `sim/tests/test_robots.py` skips them.
- These robots are drawn from meshes: `sim_manifest/v1` names them and the browser fetches one buffer from
  `GET <sim server>/sessions/<id>/meshes?token=...`.
- The Robot Pack, the parts list and the item size/weight limits exist for the SO-101 only
  (`jobs/pricing.py::not_for_sale`, `bom.py`).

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

## Testing notes

- `uv run pytest` covers the scene compiler, IK, sim contracts, controller episodes, the rule parser, pricing gates,
  the training paywall and Creem signatures. Tests never call Claude, Keenable or Creem.
- Browser checks so far were Playwright scripts driving the site headlessly (not in the repo).
- On a Mac shell without `DISPLAY`, `kone_sim/__init__.py` sets `MUJOCO_GL=egl` and the import fails; run
  `MUJOCO_GL=cgl uv run pytest`.
- Never use `pkill -f` with a pattern that also appears in your own command line.
