# On-Call Rotation

## Model

- **One primary** on-call engineer at all times. Weekly rotation, Tue 10:00
  local handoff. The choice of Tuesday (not Monday) gives the outgoing on-call
  one normal working day at the start of the week to write up anything
  in-flight before the next person picks up.
- **One secondary** on-call, paged only if primary doesn't acknowledge within
  10 minutes.
- **Incident commander** is a separate role for SEV-1: any senior engineer can
  take it; primary on-call stays focused on technical mitigation.

## Eligibility

To be in the primary rotation, an engineer must have:

1. Shadowed at least one prior week of on-call with the rotating primary.
2. Completed a tabletop exercise on each of RB-001 through RB-005.
3. Read all postmortems in [`incident-postmortems/`](incident-postmortems/).
4. Successfully exec'd at least one production deploy.

Secondary rotation has the same bar; primary requires also having handled
at least one SEV-2+ incident as secondary.

## Handoff

Every Tuesday at handoff, outgoing on-call writes a Slack thread in
`#capital-markets-oncall` covering:

- Open incidents (link to ticket)
- Any "ticking time bomb" deferrals (e.g. "DLQ has 30 events from yesterday;
  webhook owner promised a fix Wed, will reprocess after")
- Anything they noticed but didn't escalate
- Any monitor that fired but they suppressed temporarily (and when the
  suppression auto-expires)

## Escalation

```
Primary on-call ──(10m no ack)──> Secondary on-call ──(15m no ack)──> Engineering manager
                                              │
                                              └──(SEV-1 declared)──> Incident commander pool
```

Within SEV-1, the IC explicitly owns:

- Stakeholder comms cadence (every 30 min minimum)
- Decision authority on rollback vs roll-forward
- Calling in additional responders

## Toil / load

On-call should be ≤ 25% of an engineer's working week. We measure:

- Pages-per-shift (target: < 2 SEV-2+ pages per week)
- Hours of focused-work disruption
- Number of SEV-3 alerts handled per shift

If we breach the target for two consecutive months, the next monthly review
must produce either a noise-reduction project or a headcount request — but
not silently absorb the load.
