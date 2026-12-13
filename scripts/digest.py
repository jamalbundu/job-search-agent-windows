import datetime
import collections
import re

import me
import settings

from common import (BOUNCE_HALT, FIRECRAWL_MONTHLY_BUDGET, interviewing, tier1_name, apollo_limit, apollo_spent_today, ACTIVE_APP_STATUSES, application_for, starred_company, load_json, norm, path, read_csv, same_company, save_json, save_state, state,
                    suppressed, today, ROLE_COLS, norm_url, write_csv)

OUTREACH_DONE = ("drafted", "sent", "replied", "bounced", "followup_drafted", "followup_sent", "queued", "talking")


def role_url(app, roles):
    if app.get("matched_role_url"):
        return app["matched_role_url"]
    from track import title_match
    return next((r["url"] for r in roles if same_company(r["company"], app["company"]) and app["role"] and title_match(r["title"], app["role"])), "")


superseded = []


def live_drafts(contacts):
    live = load_json("data/drafts_live.json", None)
    if not live:
        return None, [], [], 0
    by_email = {c["email"].lower(): c for c in contacts}
    out, reply_drafts, other = [], [], 0
    superseded.clear()
    for d in live.get("drafts", []):
        c = next((by_email[e.lower()] for e in d.get("to", []) if e.lower() in by_email), None)
        if not c:
            other += 1
            continue
        if d.get("id") and d["id"] == c.get("superseded_draft_id"):
            superseded.append(f"{c['name']}, {c.get('title', '')} at {c['company']}: superseded, send the applications-account version (subject \"{c.get('draft_subject', '')}\")")
            continue
        if (d.get("id") and d["id"] == c.get("reply_draft_id")) or c.get("status") == "replied":
            reply_drafts.append(c)
            continue
        app = application_for(c["company"])
        role = (app or {}).get("role") if c["mode"] == "applied" else c.get("role_title", "")
        flags = []
        if c["mode"] == "applied" and not role:
            flags.append("role not named - generic wording, please check")
        if d.get("id") and d["id"] == c.get("followup_draft_id"):
            flags.append("day-7 follow-up in the same thread")
        if c["mode"] == "referral":
            flags.append("pre-application referral ask, not applied yet")
        if c.get("alumni") == "yes":
            flags.append(f"fellow Alum line, sourced from {c.get('alumni_source') or 'Apollo school data'}")
        if c.get("affil_confidence") == "verified" and c.get("affil_org"):
            flags.append(f"{c['affil_org']} match, source {c['affil_source_url']}")
        if starred_company(c["company"]):
            flags.insert(0, "STARRED")
        out.append({"line": f"{c['name']}, {c['title']} at {c['company']} ({role or me.ROLE_FAMILY + ' role'})"
                            + "".join(f" [{f}]" for f in flags), "email": c["email"]})
    return live.get("date", ""), out, reply_drafts, other


def priority_sections(contacts, s, day):
    from common import active_overrides, override_apollo_limit, override_day_limit, INBOX1
    from outreach import priority_group, PRIORITY_GROUPS, explain
    out = []
    for n, o in active_overrides().items():
        if o.get("order") != "priority":
            continue
        mine = [c for c in contacts if same_company(c["company"], n)]
        today_rows = [c for c in mine if (c.get("drafted_at") or "")[:10] == day and c["status"] not in ("found",)]
        waiting = [c for c in mine if c["status"] == "drafted"]
        reached = [c for c in mine if c["status"] in ("drafted", "sent", "followup_drafted", "followup_sent", "replied", "bounced", "talking", "skipped")]
        acct = collections.Counter(c.get("draft_account") or me.OUTREACH for c in today_rows)
        spend = ((s.get("override_spend") or {}).get(day) or {}).get(n, {"apollo": 0, "firecrawl": 0})
        lines = [f"Drafted today: {len(today_rows)} of {override_day_limit(o)} ({acct.get(INBOX1, 0)} in {INBOX1}, {acct.get(me.OUTREACH, 0)} in {me.OUTREACH})",
                 f"Apollo today for {n}: {spend['apollo']} of {override_apollo_limit(o)} credits | Firecrawl today for {n}: {spend['firecrawl']} credits",
                 f"Week quota left: {max(0, o['total'] - len(reached))} of {o['total']} (exception ends after {o['until']})"]
        short = (s.get("override_shortfall") or {}).get(n)
        if short and short.get("date") == day:
            lines.append(f"Unused quota today: {short['due'] - short['picked']} drafts ({short['why']})")
        sup = [c for c in waiting if c.get("superseded_draft_id")]
        if sup:
            lines.append(f"Superseded outreach-account copies ({len(sup)}): send only the applications-account version of " + ", ".join(c["name"] for c in sup)
                         + "; each person is counted once")
        for c in sorted(waiting, key=lambda c: (priority_group(c) or 9, c["name"])):
            g = priority_group(c)
            src = []
            if c.get("affil_confidence") == "verified" and c.get("affil_org"):
                src.append(f"{c['affil_org']} match, source {c['affil_source_url']}")
            if c.get("alumni") == "yes":
                src.append(f"{me.SCHOOL_SHORT} alum, source {c.get('alumni_source') or 'Apollo school data'}")
            lines.append(f"[{c.get('draft_account') or me.OUTREACH}] {c['name']}, {c.get('title', '')} | group {g}: {PRIORITY_GROUPS.get(g, 'unranked')} | "
                         f"why: {explain(c)}" + "".join(f" | {x}" for x in src)
                         + (" | outreach-account copy SUPERSEDED, send the applications-account version" if c.get("superseded_draft_id") else ""))
        out.append((f"{n.upper()} PRIORITY ({len(waiting)} drafts waiting; account shown in brackets)", lines))
    return out


def starred_lines(contacts, apps, s):
    from outreach import REACHED, STARRED_SLOTS, STARRED_WAVE_GAP_DAYS, kind_of, wave_of
    convos = load_json("data/conversations.json", {}).values()
    out = []
    for a in [a for a in apps if a.get("starred") == "yes" and a["confirmed"] == "yes" and a["status"] in ACTIVE_APP_STATUSES]:
        since = s.get("starred_since", {}).get(f"{norm(a['company'])}|{norm(a['role'])}", a["date_applied"])
        reached = [c for c in contacts if same_company(c["company"], a["company"]) and c["status"] in REACHED + ("talking",)]
        personal = [v for v in convos if v.get("company") and same_company(v["company"], a["company"])
                    and v.get("last_from") == "me" and v.get("last_date", "")[:10] >= since]
        gone_out = any(c.get("last_contacted", "") >= since for c in reached) or personal
        dates = sorted(c["last_contacted"] for c in reached if c.get("last_contacted"))
        who = ", ".join(f"{kind_of(c)} {c['name']} ({c['status']} {c.get('last_contacted', '')})" for c in reached) or "none"
        if any(c["status"] == "replied" for c in reached):
            step = "stopped: " + ", ".join(c["name"] for c in reached if c["status"] == "replied") + " replied"
        elif not gone_out:
            step = "OWED TODAY: no outreach since the star" + ("" if reached else " (needs contacts: Apollo search)")
        elif any(wave_of(c) == 2 for c in reached) or len(reached) >= STARRED_SLOTS:
            step = f"step 2 of 2 done ({len(reached)}/{STARRED_SLOTS} contacts)"
        else:
            due = (datetime.date.fromisoformat(dates[0]) + datetime.timedelta(days=STARRED_WAVE_GAP_DAYS)).isoformat()
            step = f"step 1 of 2 done (alumni + recruiter); step 2 (hiring manager or a team member) due from {due} if nobody replies"
        out.append(f"{a['company']}: {a['role'] or '(role not named)'} | applied {a['date_applied']} | starred {since} | "
                   f"outreach: {'yes' if gone_out else 'NO'} | {step} | contacts: {who}")
    return out


def tier_reply_lines(rows):
    from outreach import TIER_NAMES
    lines = []
    for t in (1, 2, 3, 4):
        g = [r for r in rows if r.get("tier") == str(t)]
        rep = sum(r["replied"] == "yes" for r in g)
        lines.append(f"{TIER_NAMES[t]}: {len(g)} sent, {rep} replied" + (f" ({rep / len(g):.0%})" if g else ""))
    return lines


def tier_recommendation(rows):
    rates = {}
    for t in ("1", "2", "3", "4"):
        g = [r for r in rows if r.get("tier") == t]
        if len(g) >= 10:
            rates[t] = sum(r["replied"] == "yes" for r in g) / len(g)
    if len(rates) < 2:
        return "Not enough sends yet to compare tiers (need 10+ in at least two tiers)."
    best = max(rates, key=rates.get)
    return f"Recommendation: move volume toward Tier {best} ({rates[best]:.0%} reply rate vs " + ", ".join(f"Tier {t} {r:.0%}" for t, r in rates.items() if t != best) + ")."


def action_lines(items, day):
    import brief
    out = []
    for a in sorted(items.values(), key=lambda a: (brief.due_info(a, day)[0] is None, brief.due_info(a, day)[0] or 0, a.get("date", ""))):
        when = brief.due_info(a, day)[1]
        out.append(f"{a['company']}: {a['todo']}" + (f" ({a['role']})" if a.get("role") else "") + f" | {when} | {a.get('link') or 'link in email from ' + a.get('date', '')[:10]}")
    return out


def talking_lines(convos, live):
    in_drafts = {t.lower() for d in live for t in d.get("to", [])}
    items = sorted(convos.items(), key=lambda kv: (kv[1].get("last_from") == "them", kv[1]["last_date"]), reverse=True)
    return [f"{v['name'] or k}, {v['company'] or 'company unknown'} | last message {v['last_date'][:10]} | last from: "
            f"{'them' if v.get('last_from') == 'them' else 'you'} | "
            f"{'REPLY DUE from you' if v.get('last_from') == 'them' else 'no reply due (waiting on them)'}"
            + (" | an outreach draft to them is still in Drafts, delete it" if k in in_drafts else "")
            for k, v in items]


def whats_working():
    rows = read_csv("data/outcomes.csv")
    n = len(rows)
    lines = [f"Sent so far: {n}, replies: {sum(r['replied'] == 'yes' for r in rows)}"]
    if n < 30:
        lines.append("Under 30 sent emails: counts only, no conclusions yet.")
    for label, key in (("Contact type", "contact_type"), ("Alumni", "alumni"), ("Company type", "company_type"),
                       ("Opener", "opener"), ("Subject style", "subject_style"), ("Send day", "send_day"), ("Send hour", "send_hour")):
        groups = collections.defaultdict(lambda: [0, 0])
        for r in rows:
            g = groups[r[key] or "unknown"]
            g[0] += 1
            g[1] += r["replied"] == "yes"
        parts = [f"{k}: {s} sent, {rep} replied" + (f" ({rep / s:.0%})" if n >= 30 else "") for k, (s, rep) in sorted(groups.items())]
        lines.append(f"{label}: " + ("; ".join(parts) or "none"))
    senti = collections.Counter(r["sentiment"] for r in rows if r["replied"] == "yes")
    if senti:
        lines.append("Reply sentiment: " + ", ".join(f"{k or 'unlabeled'} {v}" for k, v in senti.items()))
    return lines


SEASON_START = settings.get("season_start")
HEARD = {"assessment", "interview", "rejected", "offer", "offer_accepted"}


def season_applications(apps):
    import vault
    def ckey(company):
        return norm(tier1_name(company) or company)
    out, have = [], set()
    for a in apps:
        if a["date_applied"] and a["date_applied"] < SEASON_START:
            continue
        unclear = a["status"] in ACTIVE_APP_STATUSES and a.get("confirmed") != "yes"
        out.append({"company": a["company"], "role": a["role"], "date": a["date_applied"], "status": a["status"], "unclear": unclear, "stage": ""})
        have.add((ckey(a["company"]), norm(a["role"])))
    stages = {}
    for company, role, date, status, stage in vault.company_applications():
        stages[ckey(company)] = re.sub(r"\[\[([^\]|]+)(\|[^\]]+)?\]\]", r"\1", stage)
        if (date and date < SEASON_START) or any(norm(role) == r for c, r in have if c == ckey(company)):
            continue
        have.add((ckey(company), norm(role)))
        out.append({"company": company, "role": role, "date": date, "status": status, "unclear": False, "stage": ""})
    for a in out:
        a["stage"] = stages.get(ckey(a["company"]), "")
    return out


def across(rows):
    return f"{len(rows)} applications across {len({norm(r['company']) for r in rows})} companies"


def season_sections(apps):
    rows = season_applications(apps)
    by_company = collections.OrderedDict()
    for r in sorted(rows, key=lambda r: r["company"].lower()):
        by_company.setdefault(r["company"], []).append(r)
    stages = []
    for company, rs in by_company.items():
        heard = [r for r in rs if r["status"] in HEARD]
        if not heard:
            continue
        stage = rs[0]["stage"]
        stages.append(f"{company}: " + (f"{stage} | " if stage else "") + "; ".join(f"{r['status']}: {r['role'] or '(role not named)'}" for r in heard))
    waiting = [r for r in rows if r["status"] in ACTIVE_APP_STATUSES and not r["unclear"]]
    rejected = [r for r in rows if r["status"] == "rejected"]
    unclear = [r for r in rows if r["unclear"]]
    counts = [f"Waiting to hear back: {across(waiting)}", f"Rejected: {across(rejected)}",
              f"Unclear status: {len(unclear)}" + (" (" + "; ".join(f"{r['company']}: {r['role'] or '(role not named)'}" for r in unclear) + ")" if unclear else ""),
              f"Counts only include applications since {SEASON_START} detected from confirmation emails in both inboxes and the vault's Companies notes."]
    deadlines = {a["company"]: a.get("deadline", "") for a in load_json("data/actions.json", {}).values() if a.get("kind") == "offer_deadline"}
    offers = [f"{r['company']}: {r['role']} | {r['status'].replace('_', ' ')}" + (f" | {r['stage']}" if r["stage"] else "")
              + f" | response deadline: {next((d for c, d in deadlines.items() if same_company(c, r['company']) and d), '') or 'none stated'}"
              for r in rows if r["status"] in ("offer", "offer_accepted")]
    return stages, counts, offers


def pending_roles(roles, s):
    seen = set(s.get("digested_urls", []))
    from jobs import wanted_location
    return sorted([r for r in roles if r["status"] in ("new", "open") and r["url"] not in seen and wanted_location(r["location"])],
                  key=lambda r: r["posted_date"], reverse=True)


def queue_first():
    if not settings.get("auto_queue"):
        return None
    try:
        import queue_all
        picks, skipped = queue_all.run()
        queue_all.report(picks, skipped, False)
        return None
    except Exception as e:
        print(f"queue_all.py failed before the digest ({e!r}); the Today line adds unqueued outreach drafts as an estimate")
        import mailer
        from common import contact_banned
        queued = {r["to"].lower() for r in mailer.load_queue() if r["status"] in ("pending", "sending", "sent")}
        out = {}
        for c in read_csv("recruiters.csv"):
            if c["status"] in ("drafted", "followup_drafted") and c["email"].lower() not in queued and not contact_banned(c["company"], c["email"]):
                a = c.get("draft_account") or me.OUTREACH
                out[a] = out.get(a, 0) + 1
        return out


def run(unqueued=None):
    roles = read_csv("roles.csv")
    contacts = read_csv("recruiters.csv")
    apps = read_csv("applications.csv")
    s = state()
    day = today().isoformat()
    _, sup_companies = suppressed()
    new = pending_roles(roles, s)
    pay = load_json("data/pay.json", {})
    import discover
    disc1, disc2, disc = discover.digest_lines(roles, pay, set(s.get("digested_urls", [])))
    found = disc1 + disc2
    live_date, waiting, reply_drafts, other = live_drafts(contacts)
    live_emails = {w["email"].lower() for w in waiting}
    touched = {c["company"] for c in contacts if c["status"] in OUTREACH_DONE or c["email"].lower() in live_emails}
    no_outreach = sorted([dict(a, url=role_url(a, roles)) for a in apps
                          if a["confirmed"] == "yes" and a["status"] in ACTIVE_APP_STATUSES and norm(a["company"]) not in sup_companies
                          and not any(same_company(a["company"], co) for co in touched)], key=lambda a: a["date_applied"], reverse=True)
    queued = load_json("data/queue.json", [])
    sent = [c for c in contacts if c.get("sent_date")]
    replied = [c for c in contacts if c.get("reply_date") or c["status"] == "replied"]
    bounced = [c for c in contacts if c["status"] == "bounced"]
    needs = [c for c in contacts if c["status"] == "replied" and not c.get("reply_handled")]
    since = s.get("since_last_run", {})
    credits = s.get("apollo_balance", "unknown")
    credits = f"{credits:,}" if isinstance(credits, int) else str(credits)

    out = [f"Job digest {day}", "",
           f"New roles: {len(found)} ({len(disc1)} tier 1, {len(disc2)} tier 2-5) | Drafts ready for your review: {len(waiting)} | Sent: {len(sent)} | "
           f"Replies: {len(replied)} | Bounces: {len(bounced)}",
           f"Bounce rate {s.get('bounce_rate', 0):.1%} | Reply rate {s.get('reply_rate', 0):.1%} ({s.get('sent_sample', 0)} sent) | "
           f"Apollo credits: {credits}" + (f" (as of {s['apollo_balance_date']})" if s.get("apollo_balance_date") else ""),
           f"Apollo spent today: {apollo_spent_today(s)} of {apollo_limit()} | left today: {max(0, apollo_limit() - apollo_spent_today(s))}"]
    from runguard import notes as run_notes
    out[1:1] = [f"WARNING: {a['detail']}" if a['detail'].startswith("BUDGET HIT") else f"WARNING: MISSED RUN: {a['detail']}" for a in s.get("missed_runs", []) if not a.get("shown")] + [f"RUN NOTE: {n}" for n in run_notes(today())]
    import vault
    out.append(vault.alumni_line(s))
    fc = vault.firecrawl(s)
    out.append(f"Firecrawl this month: {fc['used']} of {FIRECRAWL_MONTHLY_BUDGET} credits | research: {vault.research_mode(s)}")
    if not FIRECRAWL_MONTHLY_BUDGET:
        out.append("Firecrawl is off (firecrawl_monthly_credits is 0 in settings.json): no career pages or research pages are read.")
    elif vault.research_mode(s) == "cache-only":
        out.append(f"FIRECRAWL AT {fc['used'] / FIRECRAWL_MONTHLY_BUDGET:.0%} OF THE MONTHLY BUDGET: research is cut to the company cache only until next month.")
    if s.get("halt"):
        out.append(f"OUTREACH HALTED: {s['halt']}")
    if live_date != day:
        out.append("WARNING: the drafts list was not refreshed from the live Drafts folder today.")

    def section(title, lines):
        out.extend(["", title] + ([f"- {l}" for l in lines] or ["- None"]))

    ready = {c["email"] for c in reply_drafts}
    starred = starred_lines(contacts, apps, s)
    section(f"1. STARRED APPLICATIONS ({len(starred)}, {sum('OWED TODAY' in l for l in starred)} owed outreach today)", starred)
    from outreach import is_weekend, tier_of, TIER_NAMES, tier4_open
    by_email = {c["email"].lower(): c for c in contacts}
    out.extend(["", f"2. DRAFTS READY FOR YOUR REVIEW IN GMAIL ({len(waiting)})"])
    from common import weekend_overrides
    if is_weekend():
        out.append(f"- Weekend: only {', '.join(weekend_overrides())} exception drafts today (see below)." if weekend_overrides()
                   else "- No drafting on weekends. The Drafts folder is unchanged until Monday's run.")
    groups = collections.OrderedDict((n, []) for n in list(TIER_NAMES.values()) + ["Day-7 follow-ups"])
    for w in waiting:
        groups["Day-7 follow-ups" if "day-7 follow-up" in w["line"] else TIER_NAMES[tier_of(by_email[w["email"].lower()])]].append(w["line"])
    for name, ls in groups.items():
        if ls:
            out.append(f"{name} ({len(ls)}):")
            out.extend(f"- {l}" for l in ls)
    if not waiting:
        out.append("- None")
    if queued:
        out.append(f"- Queued for later days: {len(queued)} ({', '.join(q['name'] + ' at ' + q['company'] for q in queued)})")
    if superseded:
        out.append(f"- SUPERSEDED copies in the outreach account ({len(superseded)}, not counted above; never send these, send the applications-account version):")
        out.extend(f"  - {x}" for x in superseded)
    if other:
        out.append(f"- Other non-outreach drafts in the folder: {other} (ignored)")
    if waiting:
        out.append("- Drafts wait in Gmail until you queue them: python scripts/queue_all.py --confirm, or set auto_queue to true in settings.json. Once queued, delete any draft you do not want before its send time." if not settings.get("auto_queue") else "- First-touch outreach drafts are queued to send (see QUEUED TO SEND). Delete any you don't want before its send time; everything else you send yourself.")
    if s.get("unfilled_slots") and not is_weekend():
        why = f"daily Apollo limit of {apollo_limit()} credits reached" if apollo_spent_today(s) >= apollo_limit() else "no eligible contacts found within today's Apollo budget"
        out.append(f"- Open slots not filled: {s['unfilled_slots']} ({why})")
    import queue_all
    out.extend([""] + queue_all.section_lines())
    for title, lines in priority_sections(contacts, s, day):
        section(title, lines)
    gf = s.get("affil_firecrawl") or {}
    gf = gf if gf.get("date") == day else {}
    matches = [c for c in contacts if c.get("affil_checked_date") == day and c.get("affil_confidence") == "verified"]
    section(f"AFFILIATION MATCHES TODAY ({len(matches)}): check each source before sending",
            [f"{c['name']}, {c['company']}: {c['affil_org']}" + (f" ({c['affil_chapter']})" if c.get("affil_chapter") else "") + f" | {c['affil_source_url']}"
             for c in matches]
            + [f"Firecrawl used today for affiliation checks: {gf.get('calls', 0)} calls, {gf.get('credits', 0)} credits ({gf.get('checked', 0)} candidates checked)"])
    section(f"3. APPLIED, NO OUTREACH YET ({len(no_outreach)})",
            [("STARRED " if a.get("starred") == "yes" else "") + f"{a['company']}: {a['role'] or '(role not named)'} | applied {a['date_applied']} | {a['status']}"
             + (f" | {a['url']}" if a["url"] else "") + (" | PAUSED: no outreach while an assessment or interview is open" if interviewing(a["company"], apps) else "") for a in no_outreach])
    from outreach import daily_cap
    outcome_rows = read_csv("data/outcomes.csv")
    week = (today() - datetime.timedelta(days=7)).isoformat()
    flags = s.get("spam_flags", [])
    rc = s.get("ramp_check", {})
    deliver = [f"Bounces: {len(bounced)} total | bounce rate {s.get('bounce_rate', 0):.1%} over the last {s.get('sent_sample', 0)} sent "
               f"(drafting stops above {BOUNCE_HALT:.0%})"]
    if s.get("bounce_warning"):
        deliver.append(f"WARNING: {s['bounce_warning']}")
    deliver.append(f"Spam flags / blocked-message notices: {sum(f.get('date', '') >= week for f in flags)} in the last 7 days, {len(flags)} total"
                   + "".join(f" | {f.get('date', '')} {f.get('email') or ''} {f.get('reason', '')}".rstrip() for f in flags[-3:]))
    deliver.append(f"Replies: {len(replied)} total | reply rate {s.get('reply_rate', 0):.1%} over the last {s.get('sent_sample', 0)} sent")
    deliver += [f"Reply rate by tier: {l}" for l in tier_reply_lines(outcome_rows)]
    deliver.append(f"Daily cap: {daily_cap(s)[1]}")
    if not tier4_open(contacts):
        deliver.append("Warning: about 50 general (tier 4) emails sent with almost no replies. Nothing is paused automatically; review the drafts and consider lowering daily_email_ceiling.")
    section("4. BOUNCES, SPAM FLAGS AND REPLIES", deliver)
    acts = action_lines(load_json("data/actions.json", {}), today())
    act_on = [f"REPLY: {c['name']} ({c['title']}) at {c['company']}, replied {c['reply_date'][:10]}: {c['reply_summary'] or 'see thread'}"
              + (" | draft response waiting in the applications account" if c["email"] in ready or c.get("reply_draft_id") else " | no draft response yet")
              for c in needs] + acts
    section(f"5. ACT ON THESE ({len(needs)} replies, {len(acts)} tasks)", act_on)
    if not acts:
        out.append("ACTION NEEDED: none")
    stages, counts, offers = season_sections(apps)
    section(f"STAGES ({len(stages)} companies heard back)", stages)
    section("COUNTS (this season)", counts)
    section(f"OFFERS ({len(offers)})", offers)
    reply_ids = {c.get("reply_draft_id") for c in contacts if c.get("reply_draft_id")}
    talk = talking_lines(load_json("data/conversations.json", {}), [d for d in load_json("data/drafts_live.json", {}).get("drafts", []) if d.get("id") not in reply_ids])
    section(f"TALKING TO ({len(talk)}, {sum('REPLY DUE' in l for l in talk)} need a reply from you)", talk)
    ns = [f"Application detected: {a['company']}: {a['role'] or '(role not named)'} | {a['date']} | {a['status']}" + ("" if a.get("confirmed") == "yes" else " | medium confidence, flagged for you to check")
          for a in since.get("applications", [])]
    for a in since.get("status_changes", []):
        label = {"rejected": "Rejection", "interview": "Interview", "assessment": "Assessment"}.get(a["status"], "Status change")
        ns.append(f"{label}: {a['company']}: {a['role'] or '(role not named)'} | now {a['status']}")
    ns += [f"{'Starred' if x['starred'] else 'Star removed (back to normal priority)'}: {x['company']}: {x['role'] or '(role not named)'}"
           for x in since.get("starred_changes", [])]
    ns += [f"Reply: {r['name']} at {r['company']} | {r['date']}" for r in since.get("replies", [])]
    ns += [f"Bounce: {b['email']} | {b['date']}" for b in since.get("bounces", [])]
    for x in since.get("calendar", []):
        ns.append(f"{x.get('kind', 'event').title()}: {x['company']}: {x.get('role') or '(role not named)'} | "
                  + (f"{x.get('when')} | calendar event created" if x.get("clear") else f"DATE UNCLEAR, check the email ({x.get('note', '')})"))
    section(f"NEW SINCE LAST RUN ({since.get('checked', 'not checked yet')})", ns)
    section("ALL REPLIES AND BOUNCES TO DATE",
            [f"Reply: {c['name']} at {c['company']} ({c.get('reply_sentiment') or 'unlabeled'})" for c in replied]
            + [f"Bounce: {c['name']} <{c['email']}> at {c['company']}" for c in bounced])
    if today().weekday() == 0:
        section("WHAT'S WORKING", whats_working() + [f"Reply rate by tier: {l}" for l in tier_reply_lines(outcome_rows)] + [tier_recommendation(outcome_rows)])
    out.extend(["", f"ROLE DISCOVERY ({len(found)} {me.LEVEL} roles in the US or remote US not listed before)"] + disc)

    import brief
    import mailer
    queue = mailer.load_queue()
    numbers = brief.state_numbers(season_applications(apps), contacts, queue, s, today(), unqueued)
    items, new_keys, n_new, n_need = brief.new_items(s, apps, load_json("data/actions.json", {}), load_json("data/conversations.json", {}), disc1, len(disc2),
                                                     today(), contacts, roles)
    fc_alert = (f"Firecrawl is at {fc['used'] / FIRECRAWL_MONTHLY_BUDGET:.0%} of the monthly budget: research is cache-only until next month."
                if FIRECRAWL_MONTHLY_BUDGET and vault.research_mode(s) == "cache-only" else "")
    apollo_short = (f"Apollo daily limit of {apollo_limit()} credits reached with {s['unfilled_slots']} draft slots unfilled."
                    if s.get("unfilled_slots") and apollo_spent_today(s) >= apollo_limit() and not is_weekend() else "")
    if not is_weekend():
        from outreach import CONTACT_TARGET
        short, why = brief.short_run(s.get("drafts_by_day", {}).get(day, 0), apollo_spent_today(s), apollo_limit(),
                                     bool((s.get("contacts_exhausted") or {}).get(day)))
        import runguard
        runguard.add_alert(why if short else "", today(), key="short")
        if short and s.get("short_logged") != day:
            vault.append_issue(why)
            s["short_logged"] = day
            save_state(s)
    alert_lines, alert_keys = brief.alerts(s, queue, run_notes(today()), live_date != day, fc_alert, apollo_short)
    fu_lines, fu_unsent, fu_action = brief.followup_lines(contacts, queue, s, today())
    alert_lines += [f"Follow-up not sent: {u}" for u in fu_unsent]
    rel = f"Runs/{day}.md"
    import board
    try:
        store = load_json(board.STORE, {})
        n_need, needs = len(board.open_items(store, today())), board.section(store, today())
        numbers["open_items"] = n_need
    except Exception as e:
        store, needs = {}, ["The action items could not be read; see ALERTS."]
        alert_lines.append(f"Action items: {e!r}")
    needs = [f"- {a}" for a in fu_action] + needs
    subject, body, html_part = brief.render(today(), numbers, items, alert_lines, n_new, n_need, rel, needs)
    text = "\n".join(out)
    with open(path("digest.md"), "w", encoding="utf-8") as fh:
        fh.write(f"Subject: {subject}\n\n{body}\n\n---\nFULL DETAIL (also in Obsidian, {rel})\n\n{text}\n")
    try:
        vault.write_full_digest(out)
        import track
        cal = [f"- {x['company']} {x.get('kind') or 'event'}: {x.get('role') or x.get('todo', '')} | {x.get('when', '')} | key {track.cal_key(x)}"
               for x in track.calendar_requests(s)]
        if cal:
            vault.set_section(vault.run_note(), "Calendar to add", cal)
        else:
            vault.remove_section(vault.run_note(), "Calendar to add")
        qs = s.get("quota_status") or {}
        if qs.get("date") == today().isoformat() and qs.get("unverified"):
            vault.set_section(vault.run_note(), "Unverified drafts (catch-all)", [f"- UNVERIFIED {u}" for u in qs["unverified"]])
    except Exception as e:
        print(f"could not write the full digest to the vault: {e!r}")
    save_json("data/digest_email.json", {"to": me.APPS, "date": day, "parts": [{"subject": subject, "body": body, "html": html_part}],
                                         "role_urls": sorted({r["url"] for r in new} | {r["url"] for r in found}), "reported": new_keys + alert_keys,
                                         "missed_shown": [k for k, x in store.items() if x["status"] == "missed" and not x.get("missed_shown")]})
    print(f"Wrote digest.md, the vault run note and data/digest_email.json: \"{subject}\", {len(body.encode())} bytes; "
          f"{len(found)} new roles ({len(disc1)} tier 1), {len(waiting)} live drafts{', STALE drafts list' if live_date != day else ''}")
    return text


def mark_sent():
    d = load_json("data/digest_email.json", {})
    s = state()
    s["digested_urls"] = sorted(set(s.get("digested_urls", [])) | set(d.get("role_urls", [])))
    s["digest_reported"] = sorted(set(s.get("digest_reported", [])) | set(d.get("reported", [])))
    s["last_digest_sent"] = d.get("date", today().isoformat())
    roles = read_csv("roles.csv")
    sent_urls = {norm_url(u) for u in d.get("role_urls", [])}
    for r in roles:
        if norm_url(r["url"]) in sent_urls and not r.get("digest_date"):
            r["digest_date"] = d.get("date", today().isoformat())
    write_csv("roles.csv", ROLE_COLS, roles)
    try:
        import vault
        vault.sync_roles()
    except Exception as e:
        print(f"role notes not refreshed: {e!r}")
    for a in s.get("missed_runs", []):
        a["shown"] = True
    import board
    board.mark_shown(d.get("missed_shown", []))
    import datetime as _dt
    import mailer
    for part in d.get("parts", []):
        mailer.try_label(mailer.label_sent_since, mailer.ACCOUNTS[0], d.get("to", mailer.REPLY_TO), part.get("subject", ""), today())
    s["last_digest_sent_at"] = _dt.datetime.now().isoformat(timespec="seconds")
    save_state(s)
    print(f"Recorded digest as sent: {len(d.get('role_urls', []))} roles will not be listed again")
