# Architecture notes

## Request flow

1. `observability.install_request_context` assigns a request id (or keeps the one from the
   load balancer), times the request and writes one access log line.
2. Routers in `ticketing/routers/` do the work. Authentication is a FastAPI dependency
   (`auth.get_current_user`, `auth.require_staff`, `auth.require_admin`).
3. Errors are turned into `{"detail", "request_id"}` responses by `errors.py`.

## Tenancy

Every customer belongs to exactly one organization. Staff (agents and admins) have no
organization and can see everything. `permissions.load_ticket` is the one place that
decides whether a ticket is visible; anything outside the caller's organization is a 404.

Customers get a reduced ticket representation (`CustomerTicketOut`): no tags, assignee or
SLA internals.

## Ticket lifecycle

```
open -> pending -> resolved -> closed
  ^        |           |
  +--------+-----------+   (reopen)
```

- A public staff reply moves `open` to `pending` (waiting on the customer).
- A customer reply moves `pending`/`resolved` back to `open`.
- Customers can close their own tickets. Everything else is staff only.
- `ticket_ops.py` holds these rules so that macros follow the same path as manual edits.

## SLA

Each priority has a first-response and a resolution target (`sla_policies`). Due dates are
computed when a ticket is created and when its priority changes. Policy changes only
affect new tickets. `?overdue=true` on the ticket list uses `sla.overdue_clause`.

## Audit log

`audit.record` stages an `audit_events` row in the same session as the change, so a
rolled-back request leaves no trace. Rows carry the request id. Passwords and hashes are
never written to the log.

## Notifications

Handlers write rows to `notifications` (the outbox) inside the request transaction.
`python -m ticketing.worker` picks up due rows, delivers them and retries with backoff.
Internal notes only notify staff watchers. Delivery is currently a log line; swapping in
a real sender means passing a different callable to `worker.run`.
