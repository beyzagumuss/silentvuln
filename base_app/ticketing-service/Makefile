.PHONY: install test lint fmt run worker migrate seed

install:
	pip install -r requirements-dev.txt

test:
	pytest

lint:
	ruff check ticketing tests migrations scripts
	ruff format --check ticketing tests migrations scripts

fmt:
	ruff format ticketing tests migrations scripts
	ruff check --fix ticketing tests migrations scripts

run:
	uvicorn ticketing.main:app --reload

worker:
	python -m ticketing.worker

migrate:
	alembic upgrade head

seed:
	python scripts/seed_dev_data.py
