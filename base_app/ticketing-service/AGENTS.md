# Project Guidelines

- Run `make test` and `make lint` to verify changes.
- Keep a change scoped to its issue and reference the issue number in the PR title.
- New endpoints go under `/api/v1` in the matching `routers/` module, with tests in the
  matching `tests/test_<resource>.py` file.
- Schema changes need a hand-numbered Alembic revision in `migrations/versions/`.
