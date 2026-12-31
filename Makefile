.PHONY: up down logs setup check train serve refresh
export PYTHONPATH := src
export MLFLOW_ENABLE_TELEMETRY := false
export MLFLOW_DISABLE_AGENT_HINT := 1
up:
	docker compose up --build -d --wait --wait-timeout 900
down:
	docker compose down
logs:
	docker compose logs --tail=50
setup:
	uv sync --locked
check:
	uv run --locked ruff check .
	uv run --locked ruff format --check .
	uv run --locked pytest -q
train:
	uv run --locked python -m dockshift train
serve:
	uv run --locked uvicorn dockshift.api:app --host 127.0.0.1 --port 8088
refresh:
	docker compose exec -T worker python -m dockshift live
