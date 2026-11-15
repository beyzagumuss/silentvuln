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

## Notification worker

Ticket events are written to the `notifications` table and delivered by a separate process:

```
python -m ticketing.worker          # poll forever
python -m ticketing.worker --once   # process one batch and exit
```

Failed deliveries are retried with exponential backoff (up to `TICKETING_NOTIFICATION_MAX_ATTEMPTS`).

## Tests

```
pytest
```
