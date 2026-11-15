# 0005. Store SLA due dates on the ticket

- Status: Accepted
- Date: 2026-08-18
- Author: Daniel Kovač

## Context

SLA due dates were computed when a ticket was serialized: created_at plus the current
policy for its priority. That was enough to display them, but:

- `?overdue=true` cannot be expressed in SQL without joining the policies and doing date
  arithmetic, which differs between SQLite and Postgres.
- Editing a policy silently moved the deadline of every open ticket, including ones that
  were already late.

## Decision

Store `first_response_due_at` and `resolution_due_at` on the ticket, computed at creation
and when the priority changes. Also store `first_responded_at` and `resolved_at`.
Migration `0010` backfills them from the current policies and the comment history.

## Consequences

Policy changes only affect new tickets (support leads prefer this). Priority changes
recompute from the original creation time, not from the change. Overdue filtering is a
plain indexed comparison.
