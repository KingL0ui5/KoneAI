.PHONY: api web test

# Backend on :8000 (brief agent, Keenable, MuJoCo sim, Creem)
api:
	cd services/api && uv run uvicorn app.main:app --port 8000

# Web app on :4321
web:
	cd apps/web && npm run dev

test:
	cd services/api && uv run pytest -q
	cd apps/web && npx tsc --noEmit -p .
