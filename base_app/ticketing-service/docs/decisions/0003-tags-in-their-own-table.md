# 0003. Tags in their own table

- Status: Accepted
- Date: 2026-07-28
- Author: Priya Raman

## Context

Tags started as a comma-separated `tickets.tags` column so we could ship something in the
first sprint. In practice:

- `?tag=bill` matched `billing` because filtering was a `LIKE`.
- The same tag shows up as `Billing`, `billing` and `billing ` depending on who typed it.
- There is no list of tags to pick from in the UI.

## Decision

Add `tags` and a `ticket_tags` join table. Tag names are lowercase, unique, at most 40
characters, and only admins can create them (`POST /tags`). Tickets reference existing tags;
unknown names are a 422 instead of silently creating a new spelling.

Migration `0006` splits the old column, normalizes the names and drops it.

## Consequences

Filtering by tag is an exact match. Agents need a tag to exist before using it, which
support leads asked for anyway. Customers no longer see tags (internal triage data).
