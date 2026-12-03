# KoneAI / Robot Policy Studio

A small warehouse describes what it packs, watches a robot arm pack those items in a simulated copy of its packing
station, and buys a Robot Pack (parts list, build steps, test report). Product context:
`context/Hackathon Team Context Robot Policy Studio.md`. Contracts with examples: `contracts/`.

## Layout

```
apps/web/            Astro + React + Tailwind website (landing page, /studio/[simId]/[...stage]). Holds no secrets.
  src/lib/api.ts       typed client for the backend; src/lib/sim.ts: sim server wire types; src/lib/stages.ts: the stages
  src/components/studio/  Studio (flow), LiveViewport (three.js), Panels (cards), ChatPanel (copilot), TrainingPanel
services/api/kone_api/  FastAPI backend, the only holder of keys
  config.py store.py     settings + keys; JSON-file store (artifacts/store.json)
  llm/                   prompts, prompt -> brief (Claude, rule parser fallback), chat edits to the brief
  integrations/          anthropic.py, keenable.py, creem.py, verda.py (one module per outside service)
  bom.py sim_client.py   Keenable-sourced parts list + motor check; calls to the sim server
  jobs/                  pricing.py (the only place prices are set), orders.py (payment -> job), pack.py (zip)
  gpu/                   workers.py (GPU worker: local or Verda, SSH tunnel), training.py (practice runs), CLI
  routes/                brief, simulations, assets, billing, jobs, training
sim/kone_sim/        scene.py (brief -> scene/v1 -> MJCF, the one scene compiler), station.py (live sim, scripted
                     controller, validation), server.py (WebSocket sim server), plus RL training templates
                     (train.py), agent.py (GPU worker agent: runs, TensorBoard, MJPEG playback via play.py)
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
- Real practice runs (PPO, `kone-train`) on the GPU worker: `TrainingPanel.tsx` (progress, stop, live curves
  polled every 5 s from `GET /api/training/{run}/scalars`, link to the full TensorBoard) and `PolicyPanel.tsx`
  (MJPEG view of the policy, score on 5 attempts, keep / not good enough), both proxied by the backend from the
  worker. The task is still the `arm` reach template, not the customer's scene.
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
  instances` for strays. The git-ignored `.env` sets `VERDA_INSTANCE_TYPE=8B300.240V` (8x B300, 240 vCPU,
  ~€99/h): an idle machine costs ~€50 before the 30-minute reaper deletes it, and the reaper only runs while the
  backend runs (stopped backend: `kone_api.gpu down` yourself). The practice-run endpoint has no login: anyone who can reach the backend can start a run
  (capped by `GPU_MAX_ACTIVE_RUNS`, default 8).

## Conventions

- SI units, z up, quaternions `[w, x, y, z]`; only `LiveViewport.tsx` converts to three.js.
- The agent only fills in `warehouse_brief/v1`; our code checks item limits and builds the scene.
- A Robot Pack can only be bought for a scene whose validation report passed (`jobs/orders.py::new_job`).
- Customer-facing copy: "your robot's brain", "practice runs", "test report"; never "safety certificate".
- Add third-party code, models and services to `CREDITS.md` as you add them.

## Known gaps (do not present these as done)

- `PracticeStage.tsx` shows synthetic metrics; real runs come from the GPU worker (`TrainingPanel.tsx`) and train
  the `arm` reach template, not a task built from the customer's scene. Feedback and added test cases from the
  Test stage are only stored.
- The Verda path has run for real (A100, then 8x RTX PRO 6000: training, curves and MJPEG through the backend).
  SB3 PPO tops out near 9k steps/s however many cores or GPUs (one trainer process steps every env); the GPU only
  does policy updates and rendering until a GPU-parallel trainer (e.g. mjlab) replaces it.
- Items cannot be added or removed in the Environment stage, and the tote and robot base cannot be moved.
- The live packing station is driven by the scripted controller in `station.py`, not by a trained policy.
- Grasping uses a weld constraint ("grasp assist"); finger grip is not simulated.
- The path after a real Creem payment (signed return, webhook, credit grant) has not been exercised.
- The paid training is still a placeholder (synthetic curves, scripted controller afterwards; the result fee is
  therefore priced on the scripted controller's test report and no GPU time is actually used), and its Creem path
  (checkout, signed return, lookup, webhook) has not been exercised with a real payment.
- No STL files, calibration wizard or ONNX export in the Robot Pack.
- `DeploymentDemo` (a lab-bench animation) and `PlatformTabs` on the landing page are illustrative, not real deployments.

## Testing notes

- `uv run pytest` covers the scene compiler, IK, sim contracts, controller episodes, the rule parser, pricing gates,
  the training paywall, Creem signatures, the Verda client (fake API) and a real tiny practice run on the local
  worker (curves and MJPEG through the proxy). Tests never call Claude, Keenable, Creem or Verda.
- Browser checks so far were Playwright scripts driving the site headlessly (not in the repo).
- On a Mac shell without `DISPLAY`, `kone_sim/__init__.py` sets `MUJOCO_GL=egl` and the import fails; run
  `MUJOCO_GL=cgl uv run pytest`.
- Never use `pkill -f` with a pattern that also appears in your own command line.
