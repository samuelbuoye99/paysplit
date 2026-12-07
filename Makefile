# Convenience commands. `make dev` is the whole setup with no provider keys.
.PHONY: help install dev serve migrate test lint seed demo docker clean

PY ?= python3

help:
	@echo "make install   install dependencies"
	@echo "make dev       .env + database + seeded demo data + server (mock providers)"
	@echo "make serve     run the API (docs at http://127.0.0.1:8000/docs)"
	@echo "make migrate   apply database migrations"
	@echo "make test      run the test suite (offline)"
	@echo "make seed      create the demo account and its rules"
	@echo "make demo      run the end-to-end demo against a running API"
	@echo "make docker    build and run Postgres + API with docker compose"

install:
	$(PY) -m pip install -r requirements.txt

dev:
	@test -f .env || cp .env.example .env
	$(MAKE) migrate
	$(MAKE) seed
	@echo ""
	@echo "API:  http://127.0.0.1:8000/docs"
	@echo "Demo: make demo"
	@echo ""
	$(PY) -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

serve:
	$(PY) -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

migrate:
	$(PY) scripts/dev_setup.py

test:
	$(PY) -m pytest -q

seed:
	$(PY) scripts/seed_demo.py

demo:
	$(PY) scripts/demo.py

docker:
	docker compose up --build

clean:
	rm -f paysplit.db
