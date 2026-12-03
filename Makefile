# One Python environment (.venv, managed by uv) for sim/ and services/api/; Node for apps/web/.
.PHONY: install sim api web test check contracts

install:
	uv sync --all-packages
	cd apps/web && npm ci

sim:        ## live sim server (the GPU machine's job)
	uv run uvicorn kone_sim.server:app --port 8100

api:        ## backend
	uv run uvicorn kone_api.main:app --port 8000

web:        ## website at http://localhost:4321
	cd apps/web && npm run dev

test:
	uv run pytest

check: test
	cd apps/web && npx tsc --noEmit && npm run build

contracts:  ## regenerate contracts/*.example.json from the code (no network)
	uv run python scripts/make_contract_examples.py
