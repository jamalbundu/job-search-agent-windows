---
type: dashboard
tags:
  - dashboard
---

# Job Search Dashboard

Open: [Instructions](obsidian://open?vault=JobSearch&file=Agent%2FInstructions) | [State](obsidian://open?vault=JobSearch&file=Agent%2FState) | [Applications](obsidian://open?vault=JobSearch&file=Applications.base) | [Contacts](obsidian://open?vault=JobSearch&file=Contacts.base). The Dashboard links only to company notes (see Companies below); each company links its contacts and applications.

Roles: every open role that matches your filters, newest first: [Open Roles](obsidian://open?vault=JobSearch&file=Roles.base) (views: All roles, T1 to T5, Have a contact, Last 24h, Not applied; roles you applied to are archived automatically).

Applications from this season (applied on or after season_start in settings.json), one note per company. Counts include only applications detected from confirmation emails.

## Your state

The same numbers as the top of the daily digest email, refreshed on every vault sync and every send cycle. Today's digest in full is in the run note for today in Runs.

```base
filters:
  and:
    - file.path == "Agent/State.md"
properties:
  note.apps_total:
    displayName: "Applications"
  note.apps_accepted:
    displayName: "Accepted"
  note.apps_offer:
    displayName: "Offer"
  note.apps_interview:
    displayName: "Interview"
  note.apps_assessment:
    displayName: "Assessment"
  note.apps_applied:
    displayName: "Applied"
  note.apps_rejected:
    displayName: "Rejected"
  note.apps_named:
    displayName: "Where"
  note.contacts_total:
    displayName: "Contacts"
  note.sent_total:
    displayName: "Sent"
  note.replies_total:
    displayName: "Replied"
  note.waiting_total:
    displayName: "Waiting"
  note.bounces:
    displayName: "Bounced"
  note.reply_rate:
    displayName: "Reply rate %"
  note.bounce_rate:
    displayName: "Bounce rate %"
  note.send_day:
    displayName: "Send day"
  note.sends_queued:
    displayName: "Queued"
  note.sends_sent_today:
    displayName: "Sent today (queue)"
views:
  - type: table
    name: Applications
    order:
      - apps_total
      - apps_accepted
      - apps_offer
      - apps_interview
      - apps_assessment
      - apps_applied
      - apps_rejected
      - apps_named
  - type: table
    name: Outreach and sends
    order:
      - contacts_total
      - sent_total
      - replies_total
      - waiting_total
      - bounces
      - reply_rate
      - bounce_rate
      - send_day
      - sends_queued
      - sends_sent_today
```

## Status

```base
filters:
  and:
    - file.path == "Agent/State.md"
formulas:
  firecrawl_share: 'if(firecrawl_budget, (firecrawl_used / firecrawl_budget * 100).round(0).toString() + "%", "")'
properties:
  note.bounce_rate:
    displayName: "Bounce rate %"
  note.base_cap:
    displayName: "Base cap"
  note.sent_today:
    displayName: "Sent today"
  note.drafted_today:
    displayName: "Drafted today"
  note.firecrawl_used:
    displayName: "Firecrawl used"
  note.firecrawl_budget:
    displayName: "Firecrawl budget"
  formula.firecrawl_share:
    displayName: "Firecrawl %"
  note.research_mode:
    displayName: "Research"
  note.apollo_spent_today:
    displayName: "Apollo today"
  note.apollo_daily_limit:
    displayName: "Apollo limit"
  note.outreach_halt:
    displayName: "Outreach halt"
views:
  - type: table
    name: Status
    order:
      - bounce_rate
      - base_cap
      - hard_ceiling
      - drafted_today
      - sent_today
      - firecrawl_used
      - firecrawl_budget
      - formula.firecrawl_share
      - research_mode
      - apollo_spent_today
      - apollo_daily_limit
      - outreach_halt
```

## Drafts ready for your review

Outreach drafts waiting in Gmail. Nothing is queued or sent until you run scripts/queue_all.py --confirm (or auto_queue is true in settings.json, in which case delete any draft you don't want before its send time).

```base
filters:
  and:
    - file.inFolder("Contacts")
    - 'status == "drafted" || status == "followup_drafted"'
views:
  - type: table
    name: Drafts ready for review
    order:
      - file.name
      - company
      - title
      - tier
      - status
      - date_drafted
```

## Affiliation matches

Verified matches with the affiliations in settings.json. Check each source before sending.

```base
filters:
  and:
    - file.inFolder("Contacts")
    - 'affil_confidence == "verified"'
views:
  - type: table
    name: Affiliation matches
    order:
      - file.name
      - company
      - affil_org
      - affil_source_url
      - affil_checked_date
      - status
```

## Follow-ups due

```base
filters:
  and:
    - file.inFolder("Contacts")
    - 'followup_due && date(followup_due) <= today()'
    - 'reply_status != "replied"'
views:
  - type: table
    name: Follow-ups due
    sort:
      - property: followup_due
        direction: ASC
    order:
      - file.name
      - company
      - title
      - date_emailed
      - followup_due
      - status
```

## Starred applications

```base
filters:
  and:
    - file.inFolder("Companies")
    - starred == true
views:
  - type: table
    name: Starred
    order:
      - file.name
      - status
      - role
      - date_applied
      - last_outreach
      - reply_status
      - stage
      - no_outreach
      - research_date
      - people
```

## No-outreach list

Permanent and manual entries plus the companies paused automatically (assessment or interview), from State:

```base
filters:
  and:
    - file.path == "Agent/State.md"
views:
  - type: table
    name: No-outreach list
    order:
      - no_outreach
      - paused_companies
```

Company notes marked `no_outreach: true`:

```base
filters:
  and:
    - file.inFolder("Companies")
    - no_outreach == true
views:
  - type: table
    name: Paused companies
    order:
      - file.name
      - status
      - stage
```

## Replies waiting on me

```base
filters:
  and:
    - file.inFolder("Contacts")
    - reply_due == true
views:
  - type: table
    name: Replies waiting
    order:
      - file.name
      - company
      - title
      - date_emailed
      - outcome
```

## Companies

Every company note (0). Each company links its contacts and applications; nothing else links here.


## Applications

![[Applications.base]]

## Contacts

![[Contacts.base]]

## Agent

- [State](obsidian://open?vault=JobSearch&file=Agent%2FState) (cap, deliverability, no-outreach list, Firecrawl)
- [Instructions](obsidian://open?vault=JobSearch&file=Agent%2FInstructions) (all rules)
- Runs: one note per day in the Runs folder (Runs/YYYY-MM-DD.md, plain text, no links); today's full digest is in its Digest (full) section
