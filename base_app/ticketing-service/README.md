# ticketing-service

Internal API behind the support desk. Customers open tickets, the support team triages and answers them.

## Local setup

```
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
alembic upgrade head
uvicorn ticketing.main:app --reload
```

## Tests

```
pytest
```
