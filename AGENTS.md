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

`/studio/<id>` Environment, `/train` Practice, `/live` Live, `/pack` Robot Pack (one `Studio` component, stage in the URL).

- Environment: prompt -> brief -> scene, then an "edit" sim session (`StationSim(controller=False)`): the arm is
  parked, the customer drags the items and the carton. Leaving the stage saves the poses
  (`POST /api/scene/{id}/layout` -> `scene.apply_layout`) as a new scene revision. The tote and robot base are fixed.
- Practice: placeholder card only; training is not built.
- Live: a "live" session (scripted controller) on the saved layout, the test report, and a feedback box
  (`POST /api/scene/{id}/feedback`, stored, read by nothing yet).
- Robot Pack: test report, parts, motor check, checkout. Creem returns land here.
- The test suite starts when the customer leaves Environment, not on every build.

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
  their ids are cached in `artifacts/store.json`.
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

- The Practice stage is a placeholder and feedback from the Live stage is only stored.
- Items cannot be added or removed in the Environment stage, and the tote and robot base cannot be moved.
- No trained policy: the robot is driven by the scripted controller in `station.py`; nothing runs on Verda yet.
- Grasping uses a weld constraint ("grasp assist"); finger grip is not simulated.
- The path after a real Creem payment (signed return, webhook, credit grant) has not been exercised.
- No STL files, calibration wizard or ONNX export in the Robot Pack.
- `DeploymentDemo` and `PlatformTabs` on the landing page are illustrative animations, not real deployments.

## Testing notes

- `uv run pytest` covers the scene compiler, IK, sim contracts, controller episodes, the rule parser, pricing gates
  and Creem signatures. Tests never call Claude, Keenable or Creem.
- Browser checks so far were Playwright scripts driving the site headlessly (not in the repo).
- On a Mac shell without `DISPLAY`, `kone_sim/__init__.py` sets `MUJOCO_GL=egl` and the import fails; run
  `MUJOCO_GL=cgl uv run pytest`.
- Never use `pkill -f` with a pattern that also appears in your own command line.
