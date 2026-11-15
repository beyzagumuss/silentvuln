# 0001. Record architecture decisions

- Status: Accepted
- Date: 2026-06-08
- Author: Elif Arslan

## Context

The service is new and the team is three people in three time zones. Most design talk
happens in PR threads and gets lost once the PR is merged.

## Decision

Keep short decision records in `docs/decisions/`. One file per decision, written when the
decision is made, in the same PR as the code. A record is a page at most.

## Consequences

Small cost per PR. Changing our minds later means a new record that supersedes the old
one, not an edit that hides what we thought at the time.
