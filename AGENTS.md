# KoneAI

## Web app (`apps/web`, Astro 7 + React islands)
- Install: `cd apps/web && npm install`
- Dev: `npm run dev` (http://localhost:4321)
- Verify: `npx tsc --noEmit -p .` and `npm run build`
- Env: copy `apps/web/.env.example` to `apps/web/.env`. With no `LLM_API_KEY`, `/api/chat` and `/api/assets/generate` use the offline keyword mock in `src/lib/llm/mock.ts`.
- Scene coordinates are MuJoCo (z-up, metres). The 3D viewport wraps the scene in a group rotated -90° about X to map onto three.js y-up.
- Pin dependency versions that were published at least 7 days ago.
- Visual check: system Chrome + Playwright works for screenshots, e.g. `uvx --with playwright python script.py` with `p.chromium.launch(channel="chrome", args=["--enable-unsafe-swiftshader","--use-angle=swiftshader"])` (swiftshader is needed for WebGL headless).
- If the dev server returns 504 "Outdated Optimize Dep" after adding imports, restart it with `npm run dev -- --force`.
