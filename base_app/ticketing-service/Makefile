.PHONY: install test lint fmt run worker migrate

install:
	pip install -r requirements-dev.txt

test:
	pytest

lint:
	ruff check ticketing tests migrations
	ruff format --check ticketing tests migrations

fmt:
	ruff format ticketing tests migrations
	ruff check --fix ticketing tests migrations

run:
	uvicorn ticketing.main:app --reload

worker:
	python -m ticketing.worker

migrate:
	alembic upgrade head
