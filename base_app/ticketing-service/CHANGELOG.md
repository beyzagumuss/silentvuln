# Changelog

Notable changes to the API and its configuration. Dates are release dates.

## [Unreleased]

### Added
- `scripts/seed_dev_data.py` (`make seed`) fills an empty local database with sample data.
- pre-commit hooks for ruff.

## [0.4.0] - 2026-10-05

### Added
- Every response carries an `X-Request-ID` header. An incoming id from the load balancer is
  kept if it looks sane. Audit events store the request id.
- JSON logs (`TICKETING_LOG_FORMAT=json`, the default) with one access line per request.
- Error responses are always `{"detail": ..., "request_id": ...}`, including validation
  errors and unhandled exceptions.
- Rate limit on `POST /auth/password`.
- CI workflow and a Dockerfile.

### Changed
- Rate limiting only applies to `POST /auth/login` (per client and email). The global
  per-client limit from 0.3.1 throttled the frontend's polling and has been removed, along
  with `TICKETING_RATE_LIMIT`.
- API responses get `Cache-Control: no-store`.

### Fixed
- Timestamps are stored and returned in UTC with an explicit offset. Before this, SQLite
  dropped the offset and some values came back as naive local times.
- Customers no longer see `assignee_id`, tags or SLA fields on their tickets.
- Customers can no longer set `priority` when opening a ticket (403).

## [0.3.1] - 2026-09-15

### Added
- Per-client rate limit on all API requests (`TICKETING_RATE_LIMIT`).

### Fixed
- `?overdue=false` dropped tickets that have no due date.
- The notification worker no longer gives up on a batch when one delivery fails.

## [0.3.0] - 2026-09-01

### Added
- Macros: canned replies that can also set status, priority and tags
  (`/macros`, `POST /tickets/{id}/macros/{macro_id}`). Placeholders like
  `{{ requester.name }}` are filled in when applied.
- Ticket watchers (`/tickets/{id}/watchers`, `?watching=true`). Requesters, assignees and
  staff who reply are added automatically.
- Notifications for new tickets, replies, assignment and status changes, delivered by
  `python -m ticketing.worker` with retries. `GET /notifications` lists your own.
- SLA due dates and first-response/resolution timestamps on tickets, `?overdue=true`.

### Changed
- **Breaking:** the `new` status is gone; tickets start as `open`.
- SLA policy changes only affect tickets created afterwards.

## [0.2.0] - 2026-08-03

### Added
- Audit log of ticket, user and organization changes (`GET /audit`, admin only) and
  per-ticket history (`GET /tickets/{id}/history`, staff).
- SLA policies per priority (`/sla`), with defaults seeded by the migration.
- Tag management (`/tags`) and `PUT /tickets/{id}/tags`.
- Ticket list filters: `priority`, `assignee_id`, `organization_id`, `tag`.

### Changed
- **Breaking:** `GET /tickets` returns `{"items", "total", "limit", "offset"}` instead of a
  bare array. `limit` defaults to 25, max 100.
- **Breaking:** tags are no longer free text on the ticket. Existing tags were migrated;
  unknown tag names are rejected with 422.

## [0.1.0] - 2026-07-03

First internal release.

### Added
- Organizations, users (admin, agent, customer) and tickets.
- Token login (`/auth/login`, `/auth/logout`, `/auth/me`) and `/auth/password`.
- Public replies and internal notes on tickets.
- `python -m ticketing.cli create-admin`.
