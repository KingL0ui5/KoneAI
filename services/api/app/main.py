from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import is_real, settings
from app.integrations import creem
from app.routes import assets, credits, jobs, simulations, ws

app = FastAPI(title="KoneAI API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings().web_url],
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
    allow_methods=["*"],
    allow_headers=["*"],
)
for module in (simulations, assets, jobs, credits, ws):
    app.include_router(module.router)


@app.get("/api/health")
def health() -> dict:
    s = settings()
    return {
        "ok": True,
        "llm": "configured" if is_real(s.llm_api_key) else "placeholder key: prompts are read by rules",
        "keenable": "api key" if is_real(s.keenable_api_key) else "placeholder key: using keyless public endpoints",
        "creem": "configured" if creem.configured() else "placeholder key: checkout disabled, simulated payment available",
        "creem_webhook": "configured" if creem.webhook_configured() else "placeholder secret: webhooks rejected",
    }
