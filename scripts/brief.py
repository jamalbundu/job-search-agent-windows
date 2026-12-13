import datetime
import html
import re
import urllib.parse

import me

from common import (DAILY_CEILING, SEND_START, apollo_limit, apollo_spent_today, contact_banned, interviewing, load_json, next_send_day, no_send_days, norm,
                    send_allowed, suppressed)

APP_ORDER = (("offer_accepted", "accepted"), ("offer", "offer"), ("interview", "interview"), ("assessment", "assessment"), ("applied", "applied"),
             ("rejected", "rejected"))
NAMED = {"accepted", "offer", "interview", "assessment"}
NOT_REACHED = {"found", "suppressed", "queued", "on_hold_rejected", "skipped"}
VAULT_NAME = me.VAULT_NAME
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
MONTH_RE = r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)"
DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b|\b" + MONTH_RE + r"\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(\d{4}))?|\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", re.I)
STATUS_LABEL = {"rejected": "Rejected", "assessment": "Assessment", "interview": "Interview", "offer": "Offer", "offer_accepted": "Offer accepted"}


def local(s):
    t = datetime.datetime.fromisoformat(s)
    return t.astimezone() if t.tzinfo is None else t


def mon_d(day):
    return f"{day:%b} {day.day}"


def sent_keys(contacts, queue, day):
    d = day.isoformat()
    keys = {(r["to"].lower(), r["kind"]) for r in queue if r["status"] == "sent" and (r.get("sent_at") or "")[:10] == d}
    keys |= {(c["email"].lower(), "first") for c in contacts if (c.get("sent_date") or "")[:10] == d}
    keys |= {(c["email"].lower(), "followup") for c in contacts if c["status"] == "followup_sent" and c.get("last_contacted") == d}
    return keys


def followups_due(contacts, apps, s, queue, day):
    sup_emails, sup_cos = suppressed()
    queued = {r["to"].lower() for r in queue if r["kind"] == "followup" and r["status"] in ("pending", "sending", "sent")}
    apps = [dict(a, confirmed=a.get("confirmed") or "yes") for a in apps]
    dates = []
    for r in contacts:
        sent = (r.get("sent_date") or "")[:10]
        if (r["status"] != "sent" or not sent or r.get("followup_draft_id") or r.get("reply_date") or r.get("last_contacted", "") > sent
                or contact_banned(r["company"], r["email"]) or r["email"].lower() in sup_emails or norm(r["company"]) in sup_cos
                or r["email"].lower() in queued or interviewing(r["company"], apps)):
            continue
        dates.append(datetime.date.fromisoformat(sent) + datetime.timedelta(days=7))
    later = [x for x in dates if x > day]
    return sum(x <= day for x in dates), min(later) if later else None


def state_numbers(apps, contacts, queue, s, day, unqueued=None):
    real = [a for a in apps if a.get("confirmed") != "no"]
    by = {label: sorted({a["company"] for a in real if a["status"] == st}) for st, label in APP_ORDER}
    counts = {label: sum(a["status"] == st for a in real) for st, label in APP_ORDER}
    send_day = day if send_allowed(day) else next_send_day(day)
    today_rows = sorted((r for r in queue if r["status"] in ("pending", "sending", "sent") and local(r["send_at"]).date() == send_day),
                        key=lambda r: local(r["send_at"]))
    extra = unqueued or {}
    by_acct = {a: sum(r["account"] == a for r in today_rows) + extra.get(a, 0) for a in me.ACCOUNTS}
    y = day - datetime.timedelta(days=1)
    due, next_due = followups_due(contacts, real, s, queue, day)
    return {"apps_total": len(real), "counts": counts, "names": by,
            "contacts_total": sum(1 for c in contacts if c["status"] not in NOT_REACHED or c.get("sent_date")),
            "sent": sum(1 for c in contacts if c.get("sent_date")),
            "replied": sum(1 for c in contacts if c.get("reply_date") or c["status"] == "replied"),
            "waiting": sum(1 for c in contacts if c["status"] in ("drafted", "followup_drafted")),
            "bounced": sum(1 for c in contacts if c["status"] == "bounced"),
            "reply_rate": float(s.get("reply_rate") or 0), "bounce_rate": float(s.get("bounce_rate") or 0),
            "send_day": send_day, "queued": sum(by_acct.values()), "by_account": by_acct,
            "start": local(today_rows[0]["send_at"]) if today_rows else None,
            "no_send_reason": "" if send_allowed(day) else ("holiday" if day.isoformat() in no_send_days() else "weekend"),
            "sent_today": len(sent_keys(contacts, queue, day)),
            "y_sent": len(sent_keys(contacts, queue, y)),
            "y_replies": sum((c.get("reply_date") or "")[:10] == y.isoformat() for c in contacts),
            "y_failed": sum(r["status"] in ("failed", "missed") and local(r["send_at"]).date() == y for r in queue),
            "followups_due": due, "next_followup": next_due, "volume": volume_lines(contacts, queue, s, day)}


def last_send_day(day):
    d = day - datetime.timedelta(days=1)
    while not send_allowed(d):
        d -= datetime.timedelta(days=1)
    return d


def volume_lines(contacts, queue, s, day):
    import settings
    if not settings.get("outreach_enabled") and not any(c.get("sent_date") for c in contacts):
        return ["Outreach is off (outreach_enabled is false in settings.json)."]
    y = last_send_day(day)
    keys = sent_keys(contacts, queue, y)
    first, fu = sum(k == "first" for _, k in keys), sum(k == "followup" for _, k in keys)
    rows = [r for r in queue if r["status"] in ("pending", "sending", "sent") and local(r["send_at"]).date() == day]
    per = {}
    for r in rows:
        per[r["company"]] = per.get(r["company"], 0) + 1
    found = (s.get("contacts_found") or {}).get(day.isoformat(), 0)
    out = [f"{mon_d(y)}: {first} of {DAILY_CEILING} new first emails sent | {fu} follow-ups sent | bounce rate {float(s.get('bounce_rate') or 0):.1%} "
           f"over the last {s.get('sent_sample', 0)} sends",
           f"Contacts found today: {found}",
           f"Today's queue: {sum(r['kind'] == 'first' for r in rows)} first emails, {sum(r['kind'] == 'followup' for r in rows)} follow-ups"
           + (" | by company: " + ", ".join(f"{k} {v}" for k, v in sorted(per.items(), key=lambda kv: (-kv[1], kv[0]))) if per else "")]
    try:
        fl, _, _ = followup_lines(contacts, queue, s, day)
        out += fl
    except Exception as e:
        out.append(f"FOLLOW-UPS: could not be counted: {e!r}")
    gap = s.get("unfilled_slots") or 0
    if gap and send_allowed(day):
        why = (f"Apollo daily limit of {apollo_limit()} credits reached" if apollo_spent_today(s) >= apollo_limit()
               else "not enough verified contacts (invalid and catch-all addresses dropped, eligible pool used up)")
        out.append(f"Unfilled: {gap} of {DAILY_CEILING} first-email slots ({why})")
    return out


def short_run(first, spent, limit, exhausted, weekend=False):
    if weekend or first >= DAILY_CEILING:
        return False, ""
    if spent >= limit:
        return False, f"{first} of {DAILY_CEILING} first emails: Apollo runaway guard reached ({spent} of {limit} credits used)"
    if exhausted:
        return False, f"{first} of {DAILY_CEILING} first emails: no eligible contacts left after searching"
    return True, (f"SHORT RUN: only {first} of {DAILY_CEILING} first emails drafted while {limit - spent} of {limit} Apollo credits remained "
                  "and eligible contacts were not used up")


def followup_lines(contacts, queue, s, day):
    from outreach import followup_plan
    due, lookups, held = followup_plan(contacts)
    d = day.isoformat()
    drafted = sum((c.get("followup_date") or "") == d for c in contacts)
    rows = [r for r in queue if r["kind"] == "followup" and local(r["send_at"]).date() >= day]
    queued = sum(r["status"] in ("pending", "sending") for r in rows)
    sent = sum(r["status"] == "sent" and (r.get("sent_at") or "")[:10] == d for r in queue if r["kind"] == "followup")
    unsent = [f"{c['name']} ({c['company']}): due, not drafted yet" for c in due]
    unsent += [f"{x['name']} ({x['company']}): cannot be built, original send not found in {x['account']} Sent (missing {', '.join(x['missing'])})" for x in lookups]
    unsent += [f"{r['to']} ({r['company']}): {r['status']}: {r['error'] or 'no detail'}" for r in queue
               if r["kind"] == "followup" and r["status"] in ("failed", "held", "cancelled") and r["error"].startswith(("gave up", "cannot thread"))]
    lines = [f"FOLLOW-UPS: {len(due) + len(lookups) + drafted + queued} due | {drafted} drafted today | {queued} queued | {sent} sent today"
             + (f" | {len(unsent)} not sent" if unsent else "")]
    lines += [f"  Not sent: {u}" for u in unsent]
    lines += [f"  Held (exception): {h['name']}, {h['company']}: {h['reason']}" for h in held]
    action = [f"Follow-up to {x['name']} ({x['company']}, {x['email']}) cannot be built: the original email was not found in {x['account']} Sent"
              for x in lookups]
    return lines, unsent, action


def state_lines(n, day):
    c, nm = n["counts"], n["names"]
    def part(label):
        return f"{label.capitalize()} {c[label]}" + (f": {', '.join(nm[label])}" if label in NAMED and nm[label] else "")
    if n["no_send_reason"]:
        today_line = f"No sends today ({n['no_send_reason']}); next send day: {n['send_day']:%a} {mon_d(n['send_day'])}"
    else:
        start = f"{n['start'].hour}:{n['start'].minute:02d}" if n["start"] else SEND_START.lstrip("0")
        a = n["by_account"]
        today_line = (f"Today: {n['queued']} email{'s' * (n['queued'] != 1)} scheduled to start {start} "
                      "(" + ", ".join(f"{n} from {acct}" for acct, n in a.items()) + ")")
    nxt = f"{n['next_followup']:%a} {mon_d(n['next_followup'])}" if n["next_followup"] else "none scheduled"
    return [f"Applications: {n['apps_total']} total",
            "  " + " | ".join(part(x) for x in ("accepted", "offer", "interview")),
            "  " + " | ".join(part(x) for x in ("assessment", "applied", "rejected")),
            f"Outreach: {n['contacts_total']} contacts | {n['sent']} sent | {n['replied']} replied | {n['waiting']} waiting | {n['bounced']} bounced",
            f"  Reply rate {n['reply_rate']:.1%} | bounce rate {n['bounce_rate']:.1%}",
            (f"Open action items: {n['open_items']} | " if "open_items" in n else "") + f"Follow-ups due: {n['followups_due']} | next due: {nxt}",
            f"Yesterday: {n['y_sent']} sent, {n['y_replies']} replies, {n['y_failed']} failed or missed",
            today_line]


def event_date(a, day):
    try:
        return datetime.date.fromisoformat(str(a.get("event_date") or "")[:10])
    except ValueError:
        pass
    try:
        ref = datetime.date.fromisoformat(str(a.get("date") or "")[:10])
    except ValueError:
        ref = day
    text = " ".join(str(a.get(k) or "") for k in ("event", "todo", "role", "snippet"))
    for m in DATE_RE.finditer(text):
        try:
            if m.group(1):
                return datetime.date.fromisoformat(m.group(1))
            if m.group(2):
                mon, d, y = MONTHS.index(m.group(2)[:3].lower()) + 1, int(m.group(3)), m.group(4)
            else:
                mon, d, y = int(m.group(5)), int(m.group(6)), m.group(7)
            if y:
                return datetime.date(int(y) + (2000 if len(y) == 2 else 0), mon, d)
            got = datetime.date(ref.year, mon, d)
            return got if got >= ref - datetime.timedelta(days=60) else datetime.date(ref.year + 1, mon, d)
        except ValueError:
            continue
    return None


def away(left):
    return "today" if left == 0 else f"{abs(left)} day{'s' * (abs(left) != 1)} " + ("away" if left > 0 else "ago")


def due_info(a, day):
    try:
        d = datetime.date.fromisoformat((a.get("deadline") or "")[:10])
    except ValueError:
        e = event_date(a, day)
        if not e:
            return None, "no deadline stated"
        left = (e - day).days
        flag = " OVERDUE" if left < 0 else " DUE WITHIN 3 DAYS" if left <= 3 else " WITHIN 7 DAYS" if left <= 7 else ""
        return left, f"event {mon_d(e)} | {away(left)}{flag}"
    left = (d - day).days
    return left, f"due {d.isoformat()}" + (" OVERDUE" if left < 0 else " DUE WITHIN 3 DAYS" if left <= 3 else "")


def reply_rate_lines(contacts, day):
    from outreach import send_class
    start = (day - datetime.timedelta(days=14)).isoformat()
    groups = {"Recruiters": [0, 0], "Team members": [0, 0], "Other": [0, 0]}
    for c in contacts:
        if start <= (c.get("sent_date") or "")[:10] < day.isoformat():
            k = send_class(c)
            g = groups["Recruiters" if k <= 1 else "Team members" if k <= 3 else "Other"]
            g[0] += 1
            g[1] += bool(c.get("reply_date") or c["status"] == "replied")
    return [f"{k}: {r} of {n} replied" + (f" ({r / n:.0%})" if n else "") for k, (n, r) in groups.items()]


def new_items(s, apps, actions, convos, tier1, tier2_count, day, contacts=None, all_roles=()):
    seen = set(s.get("digest_reported", []))
    since = s.get("since_last_run", {})
    conf = {(norm(a["company"]), norm(a["role"])): a for a in apps}
    out = {"apps": [], "status": [], "replies": [], "actions": [], "roles": [], "tier2": tier2_count, "weekly": [], "closed": 0}
    keys, need = [], 0

    def fresh(k):
        if k in seen or k in keys:
            return False
        keys.append(k)
        return True
    for a in since.get("applications", []):
        if fresh(f"app|{norm(a['company'])}|{norm(a['role'])}"):
            c = (conf.get((norm(a["company"]), norm(a["role"]))) or {}).get("confidence", "")
            flag = f" ({c} confidence, please check)" if (c in ("medium", "low") or a.get("confirmed") not in (None, "yes")) else ""
            out["apps"].append(f"{a['company']}: {a['role'] or '(role not named)'} | applied {a.get('date', '')}{flag}")
    for a in since.get("status_changes", []):
        if fresh(f"status|{norm(a['company'])}|{norm(a['role'])}|{a['status']}"):
            out["status"].append(f"{STATUS_LABEL.get(a['status'], a['status'].title())}: {a['company']}: {a['role'] or '(role not named)'}")
    last = s.get("last_digest_sent_at", "")
    talk = {k.lower(): v for k, v in convos.items()}
    for r in since.get("replies", []):
        if fresh(f"reply|{r.get('email', '').lower()}|{r.get('date', '')}"):
            due = (talk.get(r.get("email", "").lower()) or {}).get("last_from", "them") == "them"
            need += due
            out["replies"].append(f"{r.get('name') or r.get('email')}, {r['company']}: {r.get('summary') or 'see thread'}" + (" | REPLY DUE from you" if due else ""))
    for k, v in convos.items():
        if v.get("last_from") == "them" and v.get("last_date", "") > last and fresh(f"reply|{k.lower()}|{v.get('last_date', '')[:10]}"):
            need += 1
            out["replies"].append(f"{v.get('name') or k}, {v.get('company') or 'company unknown'}: {v.get('subject') or 'new message'} | REPLY DUE from you")
    for mid, a in sorted(actions.items(), key=lambda kv: (due_info(kv[1], day)[0] is None, due_info(kv[1], day)[0] or 0)):
        left, when = due_info(a, day)
        is_new = f"action|{mid}" not in seen
        if is_new:
            fresh(f"action|{mid}")
            need += 1
            out["actions"].append(f"{a['company']}: {a['todo']} | {when}")
    for r in tier1:
        out["roles"].append(f"{r['company']}: {r['title']} | {r['location']} | {r.get('pay_label', 'pay: unknown')} | {r['url']}")
    for r in all_roles:
        if r["status"] == "closed" and r.get("closed_reason") and fresh(f"closed|{r['url']}|{r.get('closed_date', '')}"):
            out["closed"] += 1
    if day.weekday() == 0 and contacts is not None:
        out["weekly"] = reply_rate_lines(contacts, day)
    new = len(out["apps"]) + len(out["status"]) + len(out["replies"]) + sum(f"action|{m}" not in seen for m in actions) + len(out["roles"])
    return out, keys, new, need


def alerts(s, queue, run_notes, live_stale, research_cache_only, apollo_short):
    seen = set(s.get("digest_reported", []))
    out, keys = [], []
    since = s.get("since_last_run", {})
    for b in since.get("bounces", []):
        k = f"bounce|{b.get('email', '')}"
        if k not in seen:
            keys.append(k)
            out.append(f"Bounce: {b.get('email')} ({b.get('date', '')})")
    for f in since.get("spam_flags", []):
        k = f"spam|{f.get('message_id') or f.get('email')}|{f.get('date', '')}"
        if k not in seen:
            keys.append(k)
            out.append(f"Spam or blocked-message notice: {f.get('email') or ''} {f.get('reason', '')} ({f.get('date', '')})".strip())
    for d in s.get("sync_drift", []):
        out.append(f"Sync: {d}")
    out += [f"Action items: {p}" for p in s.get("action_problems", [])]
    if s.get("halt"):
        out.append(f"OUTREACH HALTED: {s['halt']}")
    al = s.get("alumni_search") or {}
    if re.search(r"sign(ed)?[ -]?out|log(ged)?[ -]?out|login|sign-?in", al.get("reason", ""), re.I):
        out.append(f"Run: Apollo browser profile is signed out; alumni search fell back to {al.get('source', 'the free API search')} ({al.get('date', '')})")
    if s.get("bounce_warning"):
        out.append(f"Bounce warning: {s['bounce_warning']}")
    out += [a["detail"] if a["detail"].startswith("BUDGET HIT") else f"MISSED RUN: {a['detail']}" for a in s.get("missed_runs", []) if not a.get("shown")]
    out += [f"Run: {n}" for n in run_notes]
    for r in queue:
        bad = r["status"] in ("failed", "missed", "cancelled", "held") or (r["status"] == "sent" and r.get("error")) or r.get("error", "").startswith("bounce hold")
        k = f"send|{r['to']}|{r['kind']}|{r['status']}|{r.get('error', '')[:40]}"
        if bad and k not in seen:
            keys.append(k)
            what = "sent, but " + r["error"] if r["status"] == "sent" else f"{r['status']}: {r.get('error') or 'no detail'}"
            out.append(f"Send {r['to']} ({r['company']}, {'follow-up' if r['kind'] == 'followup' else 'first email'}): {what}")
    if live_stale:
        out.append("The drafts list was not refreshed from the live Drafts folder today.")
    if research_cache_only:
        out.append(research_cache_only)
    if apollo_short:
        out.append(apollo_short)
    from common import apollo_low, today
    if apollo_low(s):
        out.append(apollo_low(s))
    qs = s.get("quota_status") or {}
    if qs.get("date") == today().isoformat():
        out += [f"Quota short: {n} {v['picked']} of {v['quota']} first emails ({v['why']})" for n, v in qs.get("short", {}).items()]
        if qs.get("unverified"):
            out.append(f"Unverified (catch-all, today only): {len(qs['unverified'])} first emails: " + "; ".join(qs["unverified"]))
    from common import day_extras, SEND_END
    if day_extras():
        d = today().isoformat()
        pushed = [r for r in queue if r["kind"] == "first" and r["status"] == "pending" and r.get("queued_at", "")[:10] == d and r["send_at"][:10] > d]
        if pushed:
            out.append(f"Pushed past {SEND_END}: {len(pushed)} first emails moved to a later day: "
                       + ", ".join(f"{r['to']} ({r['company']}, {r['send_at'][:10]})" for r in pushed))
    return out, keys


def obsidian_url(rel):
    return f"obsidian://open?vault={VAULT_NAME}&file={urllib.parse.quote(rel)}"


def render(day, numbers, items, alert_lines, new, need, run_note_rel, needs=None):
    subject = f"Job digest {mon_d(day)}: " + (f"{new} new, {need} need{'s' if need == 1 else ''} you" if new or need else "nothing new")
    top = [a for a in alert_lines if a.startswith(("OUTREACH HALTED", "Run: ", "MISSED RUN"))]
    alert_lines = [a for a in alert_lines if a not in top]
    body = ([f"ALERT: {a.removeprefix('Run: ')}" for a in top] + [""] if top else []) + (["ACTION NEEDED"] + needs + [""] if needs else []) + ["YOUR STATE"] + state_lines(numbers, day) + ["", "OUTREACH VOLUME"] + numbers.get("volume", [])
    sections = [("New applications", items["apps"]), ("Status changes", items["status"]), ("Replies to your outreach", items["replies"]),
                ("Action needed", items["actions"]), ("New tier 1 roles", items["roles"]),
                ("Reply rate by recipient type, last 14 days", items.get("weekly", []))]
    shown = [(t, ls) for t, ls in sections if ls]
    body.append("")
    gone = items.get("closed", 0)
    if shown or items["tier2"] or gone:
        body.append("NEW SINCE LAST DIGEST")
        for t, ls in shown:
            body += [f"{t}:"] + [f"- {l}" for l in ls]
        if items["tier2"]:
            body.append(f"{items['tier2']} more tier 2-5 role{'s' * (items['tier2'] != 1)} in Obsidian")
        if gone:
            body.append(f"{gone} role{'s' * (gone != 1)} closed")
    else:
        body.append("NEW SINCE LAST DIGEST: nothing new")
    if alert_lines:
        body += ["", "ALERTS"] + [f"- {a}" for a in alert_lines]
    body += ["", f"FULL DETAIL: Dashboard.md in the vault and today's digest note ({run_note_rel})"]
    text = "\n".join(body)
    return subject, text, to_html(body, run_note_rel)


def to_html(lines, run_note_rel):
    out = []
    for l in lines:
        if l.startswith("FULL DETAIL:"):
            out.append(f'<p style="margin:14px 0 0"><b>FULL DETAIL:</b> <a href="{obsidian_url("Dashboard")}">Obsidian Dashboard</a> and '
                       f'<a href="{obsidian_url(run_note_rel[:-3])}">today\'s digest note</a></p>')
            continue
        if not l:
            continue
        esc = html.escape(l)
        esc = re.sub(r"(https?://[^\s<]+)", lambda m: f'<a href="{m.group(1)}">{m.group(1)}</a>', esc)
        if re.match(r"\+\d+ more: Action Items note", l):
            esc = f'{esc.split(":")[0]}: <a href="{obsidian_url("Action Items")}">Action Items note</a>'
        if l.startswith("ALERT: "):
            out.append(f'<div style="color:#b00020;font-weight:bold">{esc}</div>')
        elif l.isupper() or l.startswith("NEW SINCE LAST DIGEST"):
            out.append(f'<h3 style="margin:16px 0 4px;font-size:15px">{esc}</h3>')
        elif l.endswith(":") and not l.startswith("- "):
            out.append(f'<div style="margin-top:8px;font-weight:bold">{esc}</div>')
        else:
            out.append(f'<div style="margin-left:{16 if l.startswith(("- ", "  ")) else 0}px">{esc.lstrip()}</div>')
    return '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.45;color:#1a1a1a">' + "".join(out) + "</div>"


def state_props(n, day):
    c, nm = n["counts"], n["names"]
    return {"apps_total": n["apps_total"], **{f"apps_{k}": v for k, v in c.items()},
            "apps_named": [f"{k}: {', '.join(v)}" for k, v in nm.items() if k in NAMED and v],
            "contacts_total": n["contacts_total"], "waiting_total": n["waiting"], "sends_queued": n["queued"],
            "send_day": n["send_day"].isoformat(), "sends_sent_today": n["sent_today"], "followups_due": n["followups_due"],
            "next_followup": n["next_followup"].isoformat() if n["next_followup"] else ""}
