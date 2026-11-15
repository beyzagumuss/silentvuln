# 0006. Notification outbox

- Status: Accepted
- Date: 2026-08-25
- Author: Daniel Kovač

## Context

Watcher notifications were sent inline, inside the request that caused them. Two problems
showed up within a week:

- A reply that failed later in the request (and was rolled back) had already sent its
  email.
- A slow mail relay made every comment request slow.

## Decision

Handlers insert rows into a `notifications` table in the same transaction as the change.
A separate worker (`python -m ticketing.worker`) delivers due rows and retries failures
with exponential backoff, up to `TICKETING_NOTIFICATION_MAX_ATTEMPTS`.

## Consequences

Notifications are delivered a few seconds late. One more process to run in each
environment. Only one worker may run until rows are claimed with a lock.
