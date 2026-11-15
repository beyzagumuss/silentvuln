# ticketing-service

Internal API behind the Halvorsen Labs support desk. Customers open tickets, the support
team triages and answers them. The web frontend and the email bridge both talk to this
service over `/api/v1`.

Stack: Python 3.11, FastAPI, SQLAlchemy 2, Alembic, SQLite (Postgres in staging/prod).

## Local setup

```
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
alembic upgrade head
python -m ticketing.cli create-admin --email you@halvorsen.example --name "Your Name"
uvicorn ticketing.main:app --reload
```

`make seed` fills an empty database with a few organizations, users and tickets.

API docs are served at http://localhost:8000/docs once the server is running.

## Notification worker

Ticket events are written to the `notifications` table and delivered by a separate process:

```
python -m ticketing.worker          # poll forever
python -m ticketing.worker --once   # process one batch and exit
```

Failed deliveries are retried with exponential backoff (up to
`TICKETING_NOTIFICATION_MAX_ATTEMPTS`). Run a single worker; there is no locking between
instances yet.

## Configuration

All settings are environment variables with the `TICKETING_` prefix (a local `.env` file
works too). See `ticketing/config.py` for defaults.

| Variable | Default | Notes |
|---|---|---|
| `TICKETING_DATABASE_URL` | `sqlite:///./ticketing.db` | |
| `TICKETING_LOG_LEVEL` | `INFO` | |
| `TICKETING_LOG_FORMAT` | `json` | `text` is easier to read locally |
| `TICKETING_SESSION_TTL_HOURS` | `12` | lifetime of a login token |
| `TICKETING_PASSWORD_HASH_ITERATIONS` | `600000` | old hashes are upgraded on login |
| `TICKETING_LOGIN_RATE_LIMIT` | `10` | attempts per window, per client and email |
| `TICKETING_LOGIN_RATE_WINDOW_SECONDS` | `300` | |
| `TICKETING_NOTIFICATION_POLL_SECONDS` | `5` | worker poll interval |

## Project layout

```
ticketing/
  main.py            app factory, router wiring
  config.py          settings
  models.py          database models
  schemas.py         request/response models
  routers/           one module per resource
  ticket_ops.py      ticket state changes shared by routers and macros
  sla.py             SLA targets and due dates
  notifications.py   who gets notified about what
  worker.py          notification delivery
  audit.py           audit trail helpers
migrations/          alembic revisions
scripts/             dev helpers (sample data)
tests/
docs/                architecture notes, decision records
```

More background in [docs/architecture.md](docs/architecture.md).

## Development

```
make test     # pytest
make lint     # ruff check + format check
make fmt      # ruff format
```

`pre-commit install` runs the same ruff checks on every commit.

### Conventions

- Branch off `main`, keep PRs small, squash-merge. Reference the issue number in the PR title.
- Every schema change gets an Alembic revision. We number them by hand (`0013_...`), and
  the migration test in `tests/test_migrations.py` must keep passing.
- New endpoints go under `/api/v1` in the matching `routers/` module, with tests next to
  the existing ones for that resource.
- Timestamps are UTC everywhere; the API returns them with an explicit offset.
- Errors are `{"detail": ..., "request_id": ...}`. Raise `HTTPException` and let the
  handlers in `errors.py` shape the response.
- User-visible changes go into `CHANGELOG.md` under "Unreleased". Bigger design changes
  get a short record in `docs/decisions/`.
- Run `make lint` before pushing, CI runs the same checks.
