# 0002. Paginated list responses

- Status: Accepted
- Date: 2026-07-14
- Author: Elif Arslan

## Context

`GET /api/v1/tickets` returned a bare JSON array of every ticket the caller could see. The
frontend needs a total for the pager, and the bigger customer organizations already have a
few thousand tickets. A bare array leaves no room to add fields without breaking clients.

## Decision

List endpoints return an object:

```json
{"items": [...], "total": 123, "limit": 25, "offset": 0}
```

`limit` defaults to 25 and is capped at 100. `offset` is a plain row offset; we can move to
cursors later without changing the envelope.

## Consequences

Breaking change for `GET /tickets`, shipped in 0.2.0 together with the frontend change.
The email bridge only reads single tickets and is not affected. New list endpoints use the
same envelope (the audit log already does).
