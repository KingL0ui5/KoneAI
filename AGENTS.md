# KoneAI

A prompt becomes a warehouse brief, Keenable sources item sizes and weights, and the backend compiles a MuJoCo robot cell (a fixed 5-axis arm with a vacuum cup shelving items from a pallet), runs practice runs, streams a live sim and sells a Robot Pack through Creem.

## Layout
- `apps/web`: Astro 7 + React islands. Pages: `/`, `/env/[simId]` (environment editor), `/env/[simId]/train` (practice), `/env/[simId]/live` (live sim), `/env/[simId]/pack` (Robot Pack + Creem).
- `services/api`: FastAPI, entry `app/main.py`.
  - `app/sim`: `robot.py` (arm + IK), `scene.py` (scene compiler `scene_to_mjcf`), `cell.py` (physics + motion planner), `practice.py` (practice runs).
  - `app/integrations`: `keenable.py`, `creem.py`.
  - `app/routes`: HTTP and WebSocket routes.
  - `services/api/data`: JSON file store, gitignored.
- `contracts/`: example JSON for each contract, plus the route table and conventions in `contracts/README.md`.

## Run
- `make api` starts the backend on :8000 and `make web` starts the web app on :4321. Both are needed.
- `make test` runs backend pytest and web tsc.

## Backend (`services/api`)
- Install: `cd services/api && uv sync`
- Tests: `uv run pytest -q`
- Python 3.13 (mujoco wheels). Dependency versions are pinned and `[tool.uv] exclude-newer` is set in `pyproject.toml`.

## Env
- Copy `services/api/.env.example` to `services/api/.env`. All API keys live there, never in `apps/web`.
- `apps/web/.env` only needs `PUBLIC_API_URL`.
- With placeholder keys:
  - The prompt is parsed by rules instead of an LLM.
  - Keenable uses its keyless public endpoints. They are rate-limited to about 10 URLs a second per IP, so lookups are serialised.
  - Creem checkout is disabled, and the Robot Pack page offers a clearly labelled simulated payment.

## Web app (`apps/web`)
- Install: `cd apps/web && npm install`
- Dev: `npm run dev` (http://localhost:4321)
- Verify: `npx tsc --noEmit -p .` and `npm run build` in `apps/web`.
- Scene coordinates are MuJoCo (z-up, metres). The 3D viewport wraps the scene in a group rotated -90° about X to map onto three.js y-up.
- Pin dependency versions that were published at least 7 days ago.
- Visual check: system Chrome + Playwright works for screenshots, e.g. `uvx --with playwright python script.py` with `p.chromium.launch(channel="chrome", args=["--enable-unsafe-swiftshader","--use-angle=swiftshader"])` (swiftshader is needed for WebGL headless).
- If the dev server returns 504 "Outdated Optimize Dep" after adding imports, restart it with `npm run dev -- --force`.

## Honesty rules for copy and UI
- The robot runs a scripted motion planner tuned by practice runs. Never call it RL, a trained neural policy, or GPU training.
- Figures without a source must be labelled "estimated, not sourced".
- Never show invented sources.
