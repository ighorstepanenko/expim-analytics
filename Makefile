.PHONY: install run test seed

install:
	uv sync

run: install
	uv run uvicorn app.main:create_app --factory --reload --port 8000

test: install
	uv run pytest -v

seed:
	rm -f data/expim.db
	@echo "Database removed; it will be recreated from data/seed.json on next start."
