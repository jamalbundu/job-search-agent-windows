import datetime
import difflib
import re

import me
import settings
from common import (BOUNCE_HALT, extra_company, APP_COLS, CONTACT_COLS, ROLE_COLS, SUPPRESSION_COLS, hiring_unit, load_json, norm, read_csv, same_company, save_json,
                    save_state, state, tier, today, write_csv)
from outreach import archive


def title_match(a, b):
    strip = r"\b(20\d\d|us|usa|new grad|new college grad|early career|university grad(uate)?|college grad|full time)\b"
    a, b = (re.sub(r"\s+", " ", re.sub(strip, " ", norm(x))).strip() for x in (a, b))
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.93


STATUS_RANK = {"applied": 0, "assessment": 1, "interview": 2, "rejected": 3, "offer": 4, "offer_accepted": 4, "withdrawn": 4}


def hold_company_contacts(companies):
    if not companies:
        return 0
    rows = read_csv("recruiters.csv")
    n = 0
    for r in rows:
        if any(same_company(r["company"], co) for co in companies) and r["status"] in ("found", "queued"):
            r["status"] = "on_hold_rejected"
            n += 1
    write_csv("recruiters.csv", CONTACT_COLS, rows)
    return n


CONFIRMATIONS = "data/confirmations.json"


def email_ids(a):
    return {x for x in (a.get("email_ids", "") + " " + a.get("message_id", "")).split() if re.fullmatch(r"[0-9a-f]{16}", x)}


def application_for_email(p, apps):
    for a in apps:
        if p["message_id"] in email_ids(a) or (p["job_number"] and p["job_number"] == a.get("job_number") and _same(a["company"], p["company"])):
            return a
    return None


def _same(a, b):
    return same_company(a, b) or norm(a).replace(" ", "") == norm(b).replace(" ", "")


def record_confirmations(found, changes):
    import detect
    apps, seen = read_csv("applications.csv"), load_json(CONFIRMATIONS, {})
    for e in found:
        p = detect.parse(e)
        if not p["message_id"] or p["kind"] == "other":
            continue
        a = application_for_email(p, apps)
        p["company"] = next((x["company"] for x in apps if _same(x["company"], p["company"])), p["company"])
        mine = [x for x in apps if _same(x["company"], p["company"]) and p["role"] and title_match(x["role"], p["role"])
                and (not p["job_number"] or not x.get("job_number") or x["job_number"] == p["job_number"])]
        same = [x for x in mine if not email_ids(x)] or ([x for x in mine if norm(x["role"]) == norm(p["role"])] if p["kind"] == "rejected" or p["job_number"] else [])
        if a is None and same:
            a = same[0]
            a["email_ids"] = " ".join(sorted(email_ids(a) | {p["message_id"]}))
            a["job_number"] = a.get("job_number") or p["job_number"]
        if a is None and p["kind"] == "applied" and p["company"] and not seen.get(p["message_id"], {}).get("review"):
            a = {"company": hiring_unit(p["company"], p["role"]), "role": p["role"], "date_applied": p["date"], "status": "applied",
                 "confidence": "high" if p["role"] else "medium", "source_email": p["source"], "message_id": p["message_id"], "account": me.APPS,
                 "matched_role_url": "", "confirmed": "yes" if p["role"] else "pending", "starred": "", "job_number": p["job_number"], "email_ids": p["message_id"]}
            if any(norm(x["company"]) == norm(a["company"]) and norm(x["role"]) == norm(a["role"]) for x in apps) and a["role"] and a["job_number"]:
                a["role"] += f" (job {a['job_number']})"
            apps.append(a)
            changes["applications"].append({"company": a["company"], "role": a["role"], "date": a["date_applied"], "status": "applied", "confirmed": a["confirmed"]})
        elif a is not None and p["kind"] == "rejected" and STATUS_RANK["rejected"] > STATUS_RANK.get(a["status"], 0):
            a["status"] = "rejected"
            changes["status_changes"].append({"company": a["company"], "role": a["role"], "status": "rejected"})
        seen[p["message_id"]] = dict(seen.get(p["message_id"], {}), **{k: p[k] for k in ("kind", "company", "role", "job_number", "date", "source")})
    write_csv("applications.csv", APP_COLS, apps)
    save_json(CONFIRMATIONS, seen)


def record_applications(found, changes=None):
    changes = changes if changes is not None else {"applications": [], "status_changes": []}
    apps = read_csv("applications.csv")
    roles = read_csv("roles.csv")
    by_key = {(norm(a["company"]), norm(a["role"])): a for a in apps}
    added = updated = marked = 0
    rejected_now = set()
    for f in found:
        f = dict(f, company=hiring_unit(f["company"], f.get("role", "")))
        k = (norm(f["company"]), norm(f["role"]))
        a = by_key.get(k) or next((x for x in apps if f.get("message_id") and f["message_id"] in email_ids(x) and (
            norm(x["role"]) == norm(f.get("role", "")) or not x["role"])), None)
        if a is None:
            a = {"company": f["company"], "role": f["role"], "date_applied": f.get("date_applied", ""),
                 "status": f.get("status", "applied"), "confidence": f.get("confidence", "medium"),
                 "source_email": f.get("source_email", ""), "message_id": f.get("message_id", ""),
                 "account": f.get("account", me.APPS), "matched_role_url": "",
                 "confirmed": "yes" if f.get("confidence", "medium") == "high" else "pending"}
            apps.append(a)
            by_key[k] = a
            added += 1
            changes["applications"].append({"company": a["company"], "role": a["role"], "date": a["date_applied"], "status": a["status"],
                                            "confirmed": a["confirmed"]})
            if a["status"] == "rejected":
                rejected_now.add(a["company"])
        elif STATUS_RANK.get(f.get("status"), 0) > STATUS_RANK.get(a["status"], 0):
            a["status"] = f["status"]
            updated += 1
            changes["status_changes"].append({"company": a["company"], "role": a["role"], "status": a["status"]})
            if a["status"] == "rejected":
                rejected_now.add(a["company"])
        if a["confidence"] == "low" or a["confirmed"] == "no":
            continue
        for r in roles:
            if same_company(r["company"], a["company"]) and title_match(r["title"], a["role"]):
                a["matched_role_url"] = a["matched_role_url"] or r["url"]
                if r["status"] != "applied":
                    r["status"] = "applied"
                    marked += 1
    write_csv("applications.csv", APP_COLS, apps)
    write_csv("roles.csv", ROLE_COLS, roles)
    live = {a["company"] for a in apps if a["status"] in ("applied", "assessment", "interview")}
    dead = {co for co in rejected_now if not any(same_company(co, l) for l in live)}
    n = hold_company_contacts(dead)
    if rejected_now:
        print(f"New rejections from {sorted(rejected_now)} (role-level). Companies with no live application left: {sorted(dead)}; "
              f"{n} contacts put on hold (not suppressed)")
    return added, updated, marked


def clean_subject(x):
    return norm(re.sub(r"^\s*((re|fwd?|fw)\s*:\s*)+", "", x or "", flags=re.I))


def subject_match(draft_subject, subject):
    return not draft_subject or clean_subject(draft_subject) == clean_subject(subject)


def metrics(rows, data=None):
    data = load_json("data/daily_quotas.json", {}) if data is None else data
    rows = [r for r in rows if not (r.get("sent_date") and extra_company(r["company"], datetime.date.fromisoformat(r["sent_date"][:10]), data))]
    sent = sorted([r for r in rows if r.get("sent_date")], key=lambda r: r["sent_date"], reverse=True)[:100]
    if not sent:
        return 0.0, 0.0, 0
    bounced = sum(r["status"] == "bounced" for r in sent)
    replied = sum(r["status"] == "replied" for r in sent)
    return bounced / len(sent), replied / len(sent), len(sent)


def followups(rows):
    cutoff = (today() - datetime.timedelta(days=7)).isoformat()
    return [{"name": r["name"], "email": r["email"], "company": r["company"], "sent_date": r["sent_date"], "mode": r["mode"]}
            for r in rows if r["status"] == "sent" and r.get("sent_date") and r["sent_date"][:10] <= cutoff
            and not r.get("followup_draft_id") and not r.get("reply_date") and r.get("last_contacted", "") <= r["sent_date"][:10]]


SELF = me.SELF
AUTO_REPLY = re.compile(r"out of (the )?office|automatic reply|auto-?reply|autoreply|auto-?response|away from (my|the) (desk|email)|on (annual |maternity |paternity )?leave|limited access to (email|my email)|delivery status|undeliverable", re.I)


def actions(ev):
    items = load_json("data/actions.json", {})
    for a in ev.get("actions", []):
        if a.get("message_id") and a["message_id"] not in items:
            items[a["message_id"]] = {k: a.get(k, "") for k in ("company", "role", "kind", "todo", "deadline", "event_date", "event", "link", "date", "account")} | {k: a[k] for k in ("who", "email", "thread_id", "check") if a.get(k)}
    done = {d["message_id"]: d.get("reason", "") for d in ev.get("actions_done", []) if d.get("message_id")}
    apps = read_csv("applications.csv")
    for mid, a in list(items.items()):
        mine = [x for x in apps if same_company(x["company"], a["company"])]
        moved_on = mine and all(x["status"] == "rejected" or (x["status"] == "offer_accepted" and a["kind"] == "offer_deadline") for x in mine)
        if mid in done or moved_on:
            del items[mid]
    save_json("data/actions.json", items)
    return len(items)


def talking(ev, rows, by_email):
    convos = load_json("data/conversations.json", {})

    def note(email, name, company, when, who, subject="", thread_id="", account=""):
        k = email.lower()
        if k in SELF or not when:
            return
        cur = convos.setdefault(k, {"name": "", "company": "", "last_date": ""})
        if when >= cur["last_date"]:
            cur.update(last_date=when, last_from=who, subject=subject or cur.get("subject", ""),
                       thread_id=thread_id or cur.get("thread_id", ""), account=account or cur.get("account", ""))
        cur["name"], cur["company"] = cur["name"] or name, cur["company"] or company

    for e in ev.get("replies", []):
        c = by_email.get(e["email"].lower())
        if c and not AUTO_REPLY.search(" ".join(str(e.get(k, "")) for k in ("subject", "summary"))):
            note(e["email"], c["name"], c["company"], e.get("datetime") or e["date"], "them", e.get("subject", ""), e.get("thread_id", ""), me.APPS)
    for e in ev.get("sent", []):
        if e["email"].lower() in convos:
            note(e["email"], "", "", e.get("datetime") or e["date"], "me", e.get("subject", ""), e.get("thread_id", ""), me.OUTREACH)
    new = 0
    for e in ev.get("conversations", []):
        email, when, out = e["email"].lower(), e.get("datetime") or e["date"], e.get("direction") == "out"
        if email in SELF:
            continue
        c = by_email.get(email)
        if out and not c:
            c = {col: "" for col in CONTACT_COLS}
            c.update(name=e.get("name", ""), email=email, company=e.get("company", ""), tier=tier(e["company"]) if e.get("company") else "2",
                     status="talking", source="applications Sent", last_contacted=when[:10], thread_id=e.get("thread_id", ""),
                     draft_subject=e.get("subject", ""))
            rows.append(c)
            by_email[email] = c
            new += 1
        elif out:
            if c["status"] in ("found", "queued", "drafted"):
                c["status"] = "talking"
            if c["status"] == "replied" and not c.get("reply_handled") and when > c.get("reply_date", ""):
                c["reply_handled"] = when
            c["last_contacted"] = max(c.get("last_contacted", ""), when[:10])
        note(email, e.get("name") or (c or {}).get("name", ""), e.get("company") or (c or {}).get("company", ""), when,
             "me" if out else "them", e.get("subject", ""), e.get("thread_id", ""), e.get("account", ""))
    save_json("data/conversations.json", convos)
    return new


def opener(core):
    for label, phrase in (settings.SETTINGS.get("opener_labels") or {}).items():
        if phrase and phrase.lower() in core.lower():
            return label
    return "other"


def subject_style(subj):
    s = (subj or "").lower()
    if "application" in s or "applicant" in s:
        return "role-in-subject"
    if "curious" in s or "question about" in s:
        return "curious-about-team"
    return "hello" if "hello" in s else "other"


def outcomes(rows):
    import zoneinfo
    from outreach import tier_of
    arc = load_json("data/draft_archive.json", {})
    out = []
    for r in rows:
        if not r.get("sent_date"):
            continue
        sd = r["sent_date"]
        dt = (datetime.datetime.fromisoformat(sd.replace("Z", "+00:00")).astimezone(zoneinfo.ZoneInfo(me.TIMEZONE))
              if "T" in sd else datetime.datetime.fromisoformat(sd))
        out.append({"tier": str(tier_of(r)), "email": r["email"], "company": r["company"], "company_type": f"tier {r['tier'] or '2'}", "role": r["role_title"],
                    "mode": r["mode"], "contact_type": r["contact_type"], "alumni": "yes" if r.get("alumni") == "yes" else "no",
                    "opener": opener(arc.get(r["email"].lower(), {}).get("core", "")), "subject_style": subject_style(r["draft_subject"]),
                    "send_day": dt.strftime("%A"), "send_hour": dt.strftime("%H:00") if "T" in sd else "",
                    "replied": "yes" if r.get("reply_date") else "no", "sentiment": r.get("reply_sentiment", ""),
                    "followup_sent": "yes" if r["status"] == "followup_sent" else "no"})
    write_csv("data/outcomes.csv", OUTCOME_COLS, out)
    log = []
    for r in rows:
        if r["status"] in ("found", "queued", "suppressed", "on_hold_rejected") and not r.get("sent_date"):
            continue
        outcome = {"replied": f"replied ({r.get('reply_sentiment') or 'unlabeled'})", "bounced": "bounced", "skipped": "skipped (draft deleted)",
                   "talking": "talking (personal email)", "drafted": "draft waiting", "followup_drafted": "follow-up draft waiting",
                   "followup_sent": "no reply after follow-up", "sent": "no reply yet"}.get(r["status"], r["status"])
        log.append({"name": r["name"], "company": r["company"], "title": r["title"], "contact_type": "alumni" if r.get("alumni") == "yes" else r["contact_type"],
                    "tier": str(tier_of(r)), "date_drafted": (r.get("drafted_at") or "")[:10], "date_emailed": (r.get("sent_date") or "")[:10],
                    "followup_date": r.get("followup_date", ""), "reply": "yes" if r.get("reply_date") else "no", "outcome": outcome, "email": r["email"]})
    write_csv("data/contact_log.csv", ["name", "company", "title", "contact_type", "tier", "date_drafted", "date_emailed", "followup_date", "reply", "outcome", "email"], log)
    return out


OUTCOME_COLS = ["tier", "email", "company", "company_type", "role", "mode", "contact_type", "alumni", "opener", "subject_style",
                "send_day", "send_hour", "replied", "sentiment", "followup_sent"]


def run():
    ev = load_json("data/gmail_events.json", None)
    rows = read_csv("recruiters.csv")
    s = state()
    if ev is not None:
        prev = s.get("since_last_run") or {}
        carry = prev if (prev.get("started") or "") > (s.get("last_digest_sent_at") or "") else {}
        since = {"checked": today().isoformat(), "started": carry.get("started") or datetime.datetime.now().isoformat(timespec="seconds"),
                 "applications": [], "status_changes": []}
        n_apps = record_applications(ev.get("applications", []), since)
        record_confirmations(ev.get("confirmations", []), since)
        if ev.get("starred_complete") is True:
            since["starred_changes"] = record_stars(ev.get("starred", []), s)
            save_json("data/stars_seen.json", {"date": today().isoformat(), "starred": ev.get("starred", [])})
        if "sent_recent" in ev:
            save_json("data/sent_seen.json", {"date": today().isoformat(), "sent": ev["sent_recent"]})
        if ev.get("action_scan"):
            save_json("data/action_scan.json", dict(ev["action_scan"], starred_complete=ev.get("starred_complete"), sent=ev.get("sent_recent", []), done=ev.get("actions_done", [])))
        since["spam_flags"] = record_spam_flags(s, ev.get("spam_flags", []))
        rows = read_csv("recruiters.csv")
        by_email = {r["email"].lower(): r for r in rows}
        counts = {"sent": 0, "followups_sent": 0, "skipped": 0, "replied": 0, "bounced": 0}
        sent_ids = set()
        inbox1 = [e for e in ev.get("conversations", []) if e.get("direction") == "out" and e.get("email", "").lower() in by_email
                  and by_email[e["email"].lower()].get("draft_account") == me.APPS
                  and (by_email[e["email"].lower()]["status"] in ("drafted", "followup_drafted")
                       or (by_email[e["email"].lower()]["status"] == "sent" and not by_email[e["email"].lower()].get("sent_message_id")))
                  and subject_match(by_email[e["email"].lower()].get("draft_subject", ""), e.get("subject", ""))]
        ev["conversations"] = [e for e in ev.get("conversations", []) if e not in inbox1]
        for e in ev.get("sent", []) + inbox1:
            c = by_email.get(e["email"].lower())
            if not c:
                continue
            when = e.get("datetime") or e["date"]
            if c["status"] == "sent" and not c.get("sent_message_id") and c.get("sent_from") and subject_match(c.get("draft_subject", ""), e.get("subject", "")):
                c["thread_id"] = e.get("thread_id", c.get("thread_id", ""))
                c["sent_message_id"] = e.get("message_id", "")
            elif c["status"] in ("drafted", "found") and subject_match(c.get("draft_subject", ""), e.get("subject", "")):
                c["status"], c["sent_date"], c["last_contacted"] = "sent", when, when[:10]
                c["thread_id"] = e.get("thread_id", c.get("thread_id", ""))
                c["sent_message_id"] = e.get("message_id", "")
                sent_ids.add(c["draft_id"])
                counts["sent"] += 1
            elif c["status"] == "followup_drafted" and subject_match(c.get("draft_subject", ""), e.get("subject", "")):
                c["status"], c["last_contacted"] = "followup_sent", when[:10]
                sent_ids.add(c["followup_draft_id"])
                counts["followups_sent"] += 1
            elif c["status"] == "replied" and c.get("reply_date") and when > c["reply_date"] and not c.get("reply_handled"):
                c["reply_handled"] = when
            if e.get("thread_id") and not c.get("thread_id"):
                c["thread_id"] = e["thread_id"]
        if "drafts_present" in ev:
            present = set(ev["drafts_present"])
            inbox1_known = "reply_drafts_present" in ev
            inbox1_present = set(ev.get("reply_drafts_present", []))
            for c in rows:
                if c.get("draft_account") == me.APPS and c["status"] in ("drafted", "followup_drafted"):
                    did = c["draft_id"] if c["status"] == "drafted" else c["followup_draft_id"]
                    if inbox1_known and did and did not in inbox1_present and did not in sent_ids:
                        if c["status"] == "drafted":
                            c["status"] = "skipped"
                            counts["skipped"] += 1
                        else:
                            c["status"], c["followup_draft_id"] = "sent", "skipped"
                    continue
                if c["status"] == "drafted" and c["draft_id"] and c["draft_id"] not in present and c["draft_id"] not in sent_ids:
                    c["status"] = "skipped"
                    counts["skipped"] += 1
                elif (c["status"] == "followup_drafted" and c["followup_draft_id"] not in present
                      and c["followup_draft_id"] not in sent_ids):
                    c["status"], c["followup_draft_id"] = "sent", "skipped"
                if ("reply_drafts_present" in ev and c.get("reply_draft_id") and not c.get("reply_handled")
                        and c["reply_draft_id"] not in present | set(ev["reply_drafts_present"])):
                    c["reply_draft_id"] = ""
        since["replies"] = []
        for e in ev.get("replies", []):
            c = by_email.get(e["email"].lower())
            if c and AUTO_REPLY.search(" ".join(str(e.get(k, "")) for k in ("subject", "summary"))):
                continue
            if c and c["status"] != "replied":
                c["status"] = "replied"
                c["sent_date"] = c.get("sent_date") or e["date"]
                c["reply_date"] = e.get("datetime") or e["date"]
                c["reply_summary"], c["reply_sentiment"] = e.get("summary", ""), e.get("sentiment", "")
                c["thread_id"] = c.get("thread_id") or e.get("thread_id", "")
                counts["replied"] += 1
                since["replies"].append({"email": c["email"], "name": c["name"], "company": c["company"], "date": c["reply_date"][:10],
                                         "summary": c["reply_summary"]})
        s.pop("replied_companies", None)
        since["bounces"] = []
        for e in ev.get("bounces", []):
            c = by_email.get(e["email"].lower())
            if c and c["status"] != "bounced":
                c["status"] = "bounced"
                c["sent_date"] = c.get("sent_date") or e["date"]
                counts["bounced"] += 1
                since["bounces"].append({"email": c["email"], "date": e["date"]})
        sup = read_csv("suppression.csv")
        for e in ev.get("stops", []):
            sup.append({"email": e.get("email", "").lower(), "name": e.get("name", ""), "company": e.get("company", ""),
                        "reason": e.get("reason", "asked to stop"), "date_added": today().isoformat()})
            c = by_email.get(e.get("email", "").lower())
            if c:
                c["status"] = "suppressed"
        write_csv("suppression.csv", SUPPRESSION_COLS, sup)
        counts["new_talking"] = talking(ev, rows, by_email)
        counts["actions_open"] = actions(ev)
        write_csv("recruiters.csv", CONTACT_COLS, rows)
        seen = set(s.get("calendar_seen", []))
        cal_new = [x for x in ev.get("calendar", []) if x.get("message_id") not in seen]
        save_json("data/calendar_pending.json", [x for x in cal_new if x.get("clear")])
        s["calendar_flags"] = s.get("calendar_flags", []) + [x for x in cal_new if not x.get("clear")]
        s["calendar_seen"] = sorted(seen | {x["message_id"] for x in cal_new if not x.get("clear")})
        since["calendar"] = cal_new
        s["recent_replies"] = ev.get("replies", [])
        s["recent_bounces"] = ev.get("bounces", [])
        for k in ("applications", "status_changes", "starred_changes", "spam_flags", "replies", "bounces", "calendar"):
            since[k] = list(carry.get(k, [])) + [x for x in since.get(k, []) if x not in carry.get(k, [])]
        s["since_last_run"] = since
        archive("data/gmail_events.json")
        print(f"Tracking: applications added/updated/roles marked applied = {n_apps}; contacts {counts}; "
              f"calendar: {sum(bool(x.get('clear')) for x in cal_new)} to create, {sum(not x.get('clear') for x in cal_new)} flagged")
    else:
        print("Tracking: no data/gmail_events.json to ingest (Claude writes it from the Gmail searches)")
    s["last_track"] = today().isoformat()
    bounce, reply, n = metrics(read_csv("recruiters.csv"))
    s["bounce_rate"], s["reply_rate"], s["sent_sample"] = bounce, reply, n
    s["bounce_warning"] = ""
    if n and bounce > BOUNCE_HALT:
        s["halt"] = f"bounce rate {bounce:.1%} over the last {n} sends is above {BOUNCE_HALT:.0%}"
        print(f"ALERT: {s['halt']}. New first emails are paused.")
    blocked = [f for f in s.get("spam_flags", []) if re.search(r"block|suspend", f"{f.get('reason', '')} {f.get('subject', '')}", re.I) and not f.get("cleared")]
    if blocked:
        s["halt"] = f"Gmail blocked or suspended notice: {blocked[-1].get('reason') or blocked[-1].get('subject', '')} ({blocked[-1].get('date', '')})"
        print(f"ALERT: {s['halt']}. All sends are paused.")
    ramp_check(s, read_csv("recruiters.csv"))
    save_state(s)
    outcomes(read_csv("recruiters.csv"))
    fu = followups(read_csv("recruiters.csv"))
    save_json("data/followups_pending.json", fu)
    print(f"Bounce rate {bounce:.1%}, reply rate {reply:.1%} (last {n} sent). Follow-ups due: {len(fu)} (drafted by python run.py draft)")
    import vault
    vault.refresh_graph(contacts=True)



def ramp_check(s, rows):
    from outreach import BASE_CAP, CAP_STEP, DAILY_MAX
    day = today()
    nxt = s.get("base_cap_next") or {}
    if nxt.get("from") and nxt["from"] <= day.isoformat():
        s["base_cap"] = nxt["cap"]
        s.pop("base_cap_next")
    if not s.get("approved_date"):
        return
    last = s.get("ramp_check", {}).get("date") or s["approved_date"]
    if (day - datetime.date.fromisoformat(last)).days < 7:
        return
    week = (day - datetime.timedelta(days=7)).isoformat()
    spam = sum(f.get("date", "") >= week for f in s.get("spam_flags", []))
    replies = sum(r.get("reply_date", "")[:10] >= week for r in rows if r.get("reply_date"))
    cap = s.get("base_cap", BASE_CAP)
    ok = s.get("bounce_rate", 0) < 0.02 and spam == 0 and replies > 0 and cap < DAILY_MAX
    s["ramp_check"] = {"date": day.isoformat(), "bounce_rate": round(s.get("bounce_rate", 0), 4), "spam_flags_7d": spam,
                       "replies_7d": replies, "cap": cap, "raise_to": min(DAILY_MAX, cap + CAP_STEP) if ok else cap}
    if ok:
        s["base_cap_next"] = {"from": (day + datetime.timedelta(days=1)).isoformat(), "cap": min(DAILY_MAX, cap + CAP_STEP)}


def record_spam_flags(s, flags):
    seen = {f.get("message_id") for f in s.get("spam_flags", [])}
    new = [f for f in flags if f.get("message_id") not in seen]
    s["spam_flags"] = s.get("spam_flags", []) + new
    return new


def record_stars(starred, s=None):
    apps = read_csv("applications.csv")
    ids = {x.get("message_id") for x in starred if x.get("message_id")}
    changes = []
    for a in apps:
        on = bool(email_ids(a) & ids)
        new = "yes" if on else ""
        if new != a.get("starred", ""):
            changes.append({"company": a["company"], "role": a["role"], "starred": bool(new)})
        if s is not None:
            since = s.setdefault("starred_since", {})
            key = f"{norm(a['company'])}|{norm(a['role'])}"
            if new and key not in since:
                since[key] = a["date_applied"] if a.get("starred") == "yes" else today().isoformat()
            elif not new:
                since.pop(key, None)
        a["starred"] = new
    write_csv("applications.csv", APP_COLS, apps)
    return changes


def replies():
    res = load_json("data/reply_draft_results.json", None)
    rows = read_csv("recruiters.csv")
    from outreach import is_weekend
    if is_weekend() and res is None:
        save_json("data/reply_drafts_pending.json", [])
        print("No drafting on weekends: reply responses wait for Monday (they stay in NEEDS YOUR REPLY).")
        return []
    if res is not None:
        by = {r["email"].lower(): r for r in rows}
        for d in res:
            if d["email"].lower() in by:
                by[d["email"].lower()]["reply_draft_id"] = d["draft_id"]
        write_csv("recruiters.csv", CONTACT_COLS, rows)
        import mailer
        tags = [(d["email"], "Re: " + by[d["email"].lower()]["draft_subject"]) for d in res if d["email"].lower() in by]
        print(f"Labeled {mailer.try_label(mailer.label_drafts, tags)} reply draft(s) {mailer.LABEL}")
        archive("data/reply_draft_results.json")
    todo = []
    save_json("data/reply_drafts_pending.json", todo)
    print("Reply drafts are disabled: replies only alert you.")
    return todo


CAL_KINDS = {"interview", "assessment", "scheduling", "offer_deadline"}


def cal_key(r):
    return r.get("key") or r.get("message_id", "")


def action_events(actions, seen, day):
    import brief
    out = []
    for mid, a in sorted(actions.items()):
        try:
            when, dl = datetime.date.fromisoformat((a.get("deadline") or "")[:10]), True
        except ValueError:
            when, dl = brief.event_date(a, day), False
        if not when or when < day or not (dl or a.get("kind") in CAL_KINDS):
            continue
        key = f"act|{norm(a['company'])}|{a.get('kind', '')}|{when.isoformat()}"
        if key in seen or mid in seen:
            continue
        out.append({"message_id": mid, "key": key, "company": a["company"], "role": a.get("role", ""), "kind": a.get("kind", ""),
                    "when": when.isoformat(), "deadline": dl, "todo": a.get("todo", ""), "link": a.get("link", ""), "clear": True, "source": "action"})
    return out


def calendar_requests(s, day=None):
    seen = set(s.get("calendar_seen", []))
    pend = [x for x in load_json("data/calendar_pending.json", []) if x.get("message_id") not in seen and cal_key(x) not in seen]
    have = {cal_key(x) for x in pend} | {x.get("message_id") for x in pend}
    pend += [x for x in action_events(load_json("data/actions.json", {}), seen, day or today()) if x["key"] not in have and x["message_id"] not in have]
    return pend


def calendar():
    res = load_json("data/calendar_results.json", None)
    s = state()
    if res is not None:
        s["calendar_seen"] = sorted(set(s.get("calendar_seen", [])) | {r["message_id"] for r in res if r.get("message_id")} | {r["key"] for r in res if r.get("key")})
        s["calendar_created"] = s.get("calendar_created", []) + res
        save_state(s)
        archive("data/calendar_results.json")
    pend = calendar_requests(s)
    save_json("data/calendar_pending.json", pend)
    print(f"Calendar events to create: {len(pend)}; recorded so far: {len(s.get('calendar_created', []))}")
    return pend
