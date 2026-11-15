# 0004. Drop the `new` ticket status

- Status: Accepted
- Date: 2026-08-06
- Author: Priya Raman

## Context

Tickets started as `new` and moved to `open` when an agent first touched them. Nobody
could agree what "touched" meant (viewing? assigning? replying?), the queue view showed
both statuses side by side, and the SLA work needs a separate first-response timestamp
anyway.

## Decision

Remove `new`. Tickets start `open`. "Has anyone answered yet" is the first-response
timestamp from the SLA work, not a status. Migration `0008` moves existing `new` tickets
and macros to `open`.

## Consequences

Clients sending `status=new` get a 422. The frontend filter was updated in the same
release.
