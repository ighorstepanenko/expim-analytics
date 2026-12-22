.PHONY: install run test lint format typecheck check seed

install:
	uv sync

run: install
	uv run uvicorn app.main:create_app --factory --reload --port 8000

test: install
	uv run pytest -v

lint: install
	uv run ruff check .
	uv run ruff format --check .

format: install
	uv run ruff check --fix .
	uv run ruff format .

typecheck: install
	uv run mypy

# everything CI would run
check: lint typecheck test

seed:
	rm -f data/expim.db
	@echo "Database removed; it will be recreated from data/seed.json on next start."
