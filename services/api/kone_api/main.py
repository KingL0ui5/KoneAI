"""Robot Policy Studio API.

    uv run uvicorn kone_api.main:app --port 8000

The website (apps/web) talks only to this service; this service talks to the sim server, Claude, Keenable and
Creem. The browser never sees a key, only a short-lived sim token.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from kone_api import config
from kone_api.integrations import anthropic, creem, keenable
from kone_api.routes import assets, auth, billing, brief, jobs, simulations, wetlab

app = FastAPI(title="Robot Policy Studio API")
# Any port on this machine may call the API, so previews and dev servers on other ports work without configuration.
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+", allow_methods=["*"], allow_headers=["*"])
for module in (brief, simulations, assets, billing, jobs, auth, wetlab):
    app.include_router(module.router)


@app.get("/api/config")
async def get_config():
    return {"llm": config.LLM_MODEL if anthropic.configured() else None, "creem_mode": creem.mode(),
            "keenable_key": keenable.keyed(),
            "catalog": {k: {f: v[f] for f in ("name", "price", "currency")} for k, v in creem.CATALOG.items()}}
