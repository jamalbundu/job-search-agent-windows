import argparse
import collections
import datetime
import fcntl
import os
import random
import re
import sys
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mailer
import me
import send_due
import settings
from common import (day_extras, quota_name, caps_lifted, company_suppressed, contact_banned, excluded_company, load_json, next_send_day, norm, override_day_limit, override_for, override_name,
                    path, read_csv, same_company, save_json, send_allowed, suppressed, write_csv, CONTACT_COLS, SEND_END, SEND_START)

TZ = ZoneInfo(me.TIMEZONE)
END = datetime.time.fromisoformat(SEND_END)
FOLLOWUP_END = datetime.time(20, 0)
GAP = (45, 75)
MIN_GAP = 45
ASAP_GAP = (45, 75)
FIRST_FOLLOWUPS = set()
HORIZON = 15
REPORT = "data/queue_report.json"
QUEUED = "already queued"
TYPE_NAMES = {0: "early-career recruiter", 1: "recruiter", 2: "new-grad team member", 3: "team member", 4: "manager"}


def banned(company, to):
    return contact_banned(company, to)


def held(company):
    try:
        import vault
        names = vault.no_outreach_names()
    except Exception:
        names = []
    return any(same_company(company, n) for n in names)


def rank(c):
    if not c:
        return 5
    try:
        import outreach
        return outreach.send_class(c)
    except Exception:
        return 5


def today_approval(day):
    a = load_json("data/send_today.json", {})
    return a if a.get("date") == day.isoformat() else {}


def requeue_ok(to, kind, queue):
    prev = [r for r in queue if r["to"] == to and r["kind"] == kind]
    if kind != "first" or not prev:
        return False
    return all(r["status"] == "missed" or (r["status"] == "skipped" and "company replied" in r["error"]) for r in prev)


def kind_for(c):
    return "followup" if c and c["status"] == "followup_drafted" else "first"


def classify(d, contacts, queue, sup, apps, hold=held):
    if len(d["to"]) != 1:
        return f"not addressed to a single recipient ({', '.join(d['to']) or 'none'})"
    to = d["to"][0]
    c = contacts.get(to)
    company = (c or {}).get("company", "")
    if banned(company, to):
        return "past employer: never contacted"
    kind = kind_for(c)
    again = requeue_ok(to, kind, queue)
    if not again and any(r["gm_msgid"] and r["gm_msgid"] == d["gm_msgid"] for r in queue) or any(
            r["to"] == to and r["kind"] == kind and r["status"] in ("pending", "sending", "sent") for r in queue):
        return QUEUED
    if c is None:
        return "not an agent outreach draft (recipient not in recruiters.csv)"
    if c["status"] in ("replied", "talking") or c.get("reply_date") or c.get("reply_draft_id"):
        return "contact has replied or is in a conversation with you"
    if (c.get("draft_account") or me.OUTREACH) != d["account"]:
        return f"superseded or duplicate copy (the agent's draft for this contact is in {c.get('draft_account') or me.OUTREACH})"
    if mailer.bare_subject(d["subject"]) != mailer.bare_subject(c.get("draft_subject", "")):
        return "subject differs from the agent's draft (written or changed by hand)"
    if kind == "followup":
        if not c.get("followup_draft_id") or not (c.get("sent_date") or c.get("sent_message_id")):
            return "follow-up without a recorded original send"
        if not d["reply_headers"] or not re.match(r"\s*re\s*:", d["subject"], re.I):
            return "follow-up draft is not threaded (no reply headers or Re: subject)"
    else:
        if d["reply_headers"] or re.match(r"\s*(re|fwd?)\s*:", d["subject"], re.I):
            return "reply or same-thread draft that isn't a tracked follow-up"
        if c.get("sent_date") or c["status"] in ("sent", "followup_sent", "bounced"):
            return "recipient already has a sent message"
        if c["status"] != "drafted":
            return f"contact status is {c['status']}, not a waiting draft"
    if not again and any(r["to"] == to and r["kind"] == kind for r in queue):
        prev = next(r for r in queue if r["to"] == to and r["kind"] == kind)
        return f"queued before and ended {prev['status']} ({prev['error'] or 'no detail'})"
    if to in sup[0] or company_suppressed(company, sup[1]) or excluded_company(company, apps) or hold(company):
        return "company or contact is suppressed, paused or on the no-outreach list"
    if d.get("problems"):
        return "; ".join(d["problems"])
    if "inbound" not in d:
        return None
    if d["inbound"]:
        return "contact has written to you"
    if kind == "first":
        if d.get("thread_others", 0):
            return "thread has other messages"
        if d.get("sent_count", 0):
            return "recipient already has a sent message from one of your accounts"
    else:
        if d.get("sent_count", 0) != 1:
            return f"expected exactly 1 earlier sent message to this person, found {d.get('sent_count', 0)}"
        if d.get("thread_problem"):
            return "cannot thread the follow-up reliably: " + d["thread_problem"]
    return None


class Gmail:
    def __init__(self):
        self.conns = {a: mailer.connect(a) for a in mailer.ACCOUNTS}

    def drafts(self):
        out = []
        for a, m in self.conns.items():
            for x in mailer.drafts(m):
                msg = x["msg"]
                rc = mailer.recipients(msg)
                out.append({"account": a, "to": rc, "subject": str(msg["Subject"] or ""), "gm_msgid": x["gm_msgid"], "thrid": x["thrid"],
                            "reply_headers": bool(msg["In-Reply-To"] or msg["References"]), "msg": msg,
                            "problems": mailer.problems(msg, a, rc[0]) if len(rc) == 1 else []})
        return out

    def probe(self, d):
        to, m = d["to"][0], self.conns[d["account"]]
        d["thread_others"] = mailer.thread_others(m, d["thrid"], d["gm_msgid"]) if d["thrid"] else 1
        d["inbound"] = any(mailer.heard_from(x, to) for x in self.conns.values())
        d["sent_count"] = sum(mailer.sent_count(x, to) for x in self.conns.values())
        d["thread_problem"] = mailer.thread_problem(m, d["msg"], to) if d["reply_headers"] else ""

    def close(self):
        for m in self.conns.values():
            try:
                m.logout()
            except Exception:
                pass


def first_day(now, start, date=None):
    if date:
        return date if send_allowed(date) else next_send_day(date)
    d = now.date()
    if not send_allowed(d) or now >= datetime.datetime.combine(d, FOLLOWUP_END, TZ):
        return next_send_day(d)
    return d


def pick_next(left, last, ok):
    fit = [c for c in left if ok(c)]
    if not fit:
        return None
    best = min(c["_rank"] for c in fit)
    top = [c for c in fit if c["_rank"] == best]
    return next((c for c in top if c["account"] != last), top[0])


def fill(left, day, start, rows, contacts, now, rng, gap=GAP):
    begin = datetime.datetime.combine(day, start, TZ)
    end = datetime.datetime.combine(day, END, TZ)
    fu_end = datetime.datetime.combine(day, FOLLOWUP_END, TZ)
    busy = [mailer.local(r["send_at"]) for r in rows if r["status"] in ("pending", "sending") and mailer.local(r["send_at"]).astimezone(TZ).date() == day]
    t = max([begin, now + datetime.timedelta(minutes=2)] + ([max(busy) + datetime.timedelta(seconds=rng.randint(*gap))] if busy else []))
    taken, picks, last = set(), [], None
    while t <= fu_end:
        c = pick_next(left, last, lambda c: id(c) not in taken and (t <= end or c.get("kind") == "followup"))
        if c is None:
            break
        taken.add(id(c))
        picks.append((c, t))
        last = c["account"]
        t += datetime.timedelta(seconds=rng.randint(*gap))
    return picks


def plan(cands, day0, start, rows, contacts, now, rng=random, gap=GAP, extras=None):
    left, out, day = list(cands), [], day0
    extras = day_extras(day0) if extras is None else extras
    for c in left:
        if c.get("kind") == "followup":
            c["_rank"] = -2 if c["to"][0].lower() in FIRST_FOLLOWUPS else -1
        elif quota_name(c["company"], extras):
            c["_rank"] = -0.5
        else:
            c["_rank"] = c.get("_rank", rank(contacts.get(c["to"][0])))
    for _ in range(HORIZON):
        if not left:
            break
        if send_allowed(day):
            picks = fill(left, day, start, rows + [p["_row"] for p in out], contacts, now, rng, gap)
            ids = {id(c) for c, _ in picks}
            left = [c for c in left if id(c) not in ids]
            out += [dict(c, send_at=t, _row=row_for(c, t, now)) for c, t in picks]
        day = next_send_day(day)
    return out, left


def row_for(c, t, now):
    r = {k: "" for k in mailer.COLS}
    r.update({k: v for k, v in (c.get("_old") or {}).items() if k in mailer.COLS})
    r.update(draft_id=c.get("draft_id", "") or r["draft_id"], account=c["account"], to=c["to"][0], subject=c["subject"], send_at=t.isoformat(timespec="seconds"),
             status="pending", force="false", kind=c.get("kind", "first"), company=c["company"], gm_msgid=c["gm_msgid"],
             queued_at=r["queued_at"] or now.isoformat(timespec="seconds"))
    return r


def section_lines(report=None, queue=None):
    report = load_json(REPORT, {}) if report is None else report
    queue = mailer.load_queue() if queue is None else queue
    cts = {c["email"].strip().lower(): c for c in read_csv("recruiters.csv")}
    rows = sorted((r for r in queue if r["status"] == "pending"), key=lambda r: mailer.local(r["send_at"]))
    out = [f"QUEUED TO SEND ({len(rows)})"]
    if not rows and not settings.get("auto_queue"):
        out.append("- Nothing is queued because auto_queue is off. Review the drafts in Gmail, then run python scripts/queue_all.py --confirm.")
    out += [f"- {mailer.local(r['send_at']).astimezone(TZ):%a %Y-%m-%d %H:%M} | {r['account']} | {r['to']} | {r['company']} | "
            f"{(cts.get(r['to']) or {}).get('role_title') or '-'} | {'day-7 follow-up' if r['kind'] == 'followup' else 'first email'}" for r in rows] or ["- None"]
    out.append("- Deleting a draft before its send time cancels it; nothing else is needed. Nothing is sent on weekends or the dates in data/no_send_days.json.")
    nq = [x for x in report.get("not_queued", []) if not x.get("ignored")]
    out += ["", f"NOT QUEUED (needs manual send) ({len(nq)})"]
    out += [f"- {x['account']} | {x['to']} | {x['company'] or '-'} | {x['subject'] or '(no subject)'} | {x['reason']}" for x in nq] or ["- None"]
    ign = len(report.get("not_queued", [])) - len(nq)
    if ign:
        out.append(f"- Plus {ign} drafts to people who aren't outreach contacts (personal or other mail), left alone.")
    return out


def refresh_vault():
    try:
        import vault
        vault.refresh_graph(contacts=True)
        vault.sync_state(vault.state(), read_csv("recruiters.csv"))
    except Exception as e:
        print(f"vault refresh failed: {e!r}")
    try:
        import digest
        digest.run()
    except Exception as e:
        with open(path("digest.md"), "a", encoding="utf-8") as fh:
            fh.write("\n" + "\n".join(section_lines()) + f"\n(digest rebuild failed: {e})\n")


def collect(src, contacts, queue, sup, apps, hold=held):
    cands, skipped = [], []
    for d in src.drafts():
        reason = classify(d, contacts, queue, sup, apps, hold)
        if reason is None:
            src.probe(d)
            reason = classify(d, contacts, queue, sup, apps, hold)
        if reason == QUEUED:
            continue
        c = contacts.get(d["to"][0]) if len(d["to"]) == 1 else None
        kind = kind_for(c)
        item = dict(d, company=(c or {}).get("company", ""), role=(c or {}).get("role_title", ""), drafted_at=(c or {}).get("drafted_at", ""), kind=kind,
                    draft_id=((c or {}).get("followup_draft_id") if kind == "followup" else (c or {}).get("draft_id", "")) or "")
        item.pop("msg", None)
        if reason:
            skipped.append({"account": d["account"], "to": ", ".join(d["to"]), "company": item["company"], "subject": d["subject"], "reason": reason,
                            "ignored": not any(t in contacts for t in d["to"])})
        else:
            cands.append(item)
    cands.sort(key=lambda c: (rank(contacts.get(c["to"][0])), c["drafted_at"], c["to"][0]))
    return cands, skipped


def asap_plan(cands, queue, contacts, now, rng=random):
    if not caps_lifted(now.date()) or not send_allowed(now.date()):
        raise SystemExit("--asap needs today's date in data/cap_override.json and today must be an allowed send day")
    moved = [r for r in queue if r["status"] == "pending"]
    keep = [r for r in queue if r["status"] != "pending"]
    items = [dict(c, _rank=c.get("_rank", rank(contacts.get(c["to"][0])))) for c in cands]
    items += [{"account": r["account"], "to": [r["to"]], "company": r["company"], "subject": r["subject"], "gm_msgid": r["gm_msgid"], "kind": r["kind"],
               "draft_id": r["draft_id"], "role": (contacts.get(r["to"]) or {}).get("role_title", ""), "_old": r,
               "_rank": rank(contacts.get(r["to"]))} for r in moved]
    start = (now + datetime.timedelta(minutes=2)).astimezone(TZ)
    picks = fill(items, now.date(), start.time().replace(microsecond=0), keep, contacts, now, rng, ASAP_GAP)
    return keep, [dict(c, send_at=t, _row=row_for(c, t, now)) for c, t in picks], len(moved)


def repack_plan(cands, queue, contacts, now, start, rng=random, day=None):
    day = day or now.date()
    if not send_allowed(day):
        raise SystemExit("--repack needs an allowed send day")
    moved = [r for r in queue if r["status"] == "pending" and r["force"] != "true" and mailer.local(r["send_at"]).astimezone(TZ).date() == day]
    keep = [r for r in queue if not any(r is x for x in moved)]
    items = [{"account": r["account"], "to": [r["to"]], "company": r["company"], "subject": r["subject"], "gm_msgid": r["gm_msgid"], "kind": r["kind"],
              "draft_id": r["draft_id"], "_old": r} for r in moved]
    picks, left = plan(items + list(cands), day, start, keep, contacts, now, rng)
    return keep + [c["_old"] for c in left if c.get("_old")], picks, [c for c in left if not c.get("_old")]


def today_plan(cands, queue, contacts, now, rng=random):
    ok = today_approval(now.date())
    if not ok or caps_lifted(now.date()) or not send_allowed(now.date()):
        raise SystemExit("--today needs today's date in data/send_today.json, an allowed send day and normal caps")
    later = [r for r in queue if r["status"] == "pending" and r["force"] != "true" and mailer.local(r["send_at"]).astimezone(TZ).date() > now.date()]
    base = [r for r in queue if not any(r is x for x in later)]
    items = [dict(c, _rank=c.get("_rank", rank(contacts.get(c["to"][0])))) for c in cands]
    items += [{"account": r["account"], "to": [r["to"]], "company": r["company"], "subject": r["subject"], "gm_msgid": r["gm_msgid"], "kind": r["kind"],
               "draft_id": r["draft_id"], "_old": r, "_rank": rank(contacts.get(r["to"]))} for r in later]
    first = [c for c in items if c["to"][0] in ok.get("requeue_missed", [])]
    rest = sorted([c for c in items if c["to"][0] not in ok.get("requeue_missed", [])], key=lambda c: mailer.local(c["_old"]["send_at"]).timestamp() if c.get("_old") else 0)
    start, out = (now + datetime.timedelta(minutes=2)).astimezone(TZ).time().replace(microsecond=0), []
    for group in (first, rest):
        picks = fill(group, now.date(), start, base + [p["_row"] for p in out], contacts, now, rng, GAP)
        out += [dict(c, send_at=t, _row=row_for(c, t, now)) for c, t in picks if t.date() == now.date()]
    used = {p["to"][0] for p in out}
    return base + [r for r in later if r["to"] not in used], out, [c for c in items if c["to"][0] not in used and not c.get("_old")]


def record_inbound(emails):
    emails = {e.lower() for e in emails}
    if not emails:
        return 0
    rows = read_csv("recruiters.csv")
    day = datetime.datetime.now(TZ).date().isoformat()
    n = 0
    for r in rows:
        if r["email"].strip().lower() in emails and not r.get("reply_date"):
            r["reply_date"], r["reply_summary"], n = day, "wrote to you (found by the queue inbox check)", n + 1
    if n:
        write_csv("recruiters.csv", CONTACT_COLS, rows)
    return n


def run(start=SEND_START, date=None, dry=False, src=None, now=None, rng=random, hold=held, lock=True, contacts=None, apps=None, asap=False, queue_rows=None, today=False, repack=False):
    start_t = datetime.time.fromisoformat(start)
    fixed = now is not None
    now = now or datetime.datetime.now(TZ)
    day0 = first_day(now, start_t, datetime.date.fromisoformat(date) if date else None)
    contacts = {c["email"].strip().lower(): c for c in read_csv("recruiters.csv")} if contacts is None else contacts
    sup, apps = suppressed(), read_csv("applications.csv") if apps is None else apps
    own = src is None
    src = src or Gmail()
    try:
        cands, skipped = collect(src, contacts, mailer.load_queue() if queue_rows is None else queue_rows, sup, apps, hold)
    finally:
        if own:
            src.close()
    fh = open(path("data", "send_due.lock"), "w") if lock and not dry else None
    try:
        if fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
        queue = mailer.load_queue() if queue_rows is None else queue_rows
        if not fixed:
            now = datetime.datetime.now(TZ)
        cands = [c for c in cands if classify(c, contacts, queue, sup, apps, lambda _: False) != QUEUED]
        if not dry and queue_rows is None:
            record_inbound([x["to"] for x in skipped if x.get("reason") == "contact has written to you"])
        if asap:
            base, picks, _ = asap_plan(cands, queue, contacts, now, rng)
            left = []
        elif repack:
            base, picks, left = repack_plan(cands, queue, contacts, now, start_t, rng, day0)
        elif today:
            base, picks, rest = today_plan(cands, queue, contacts, now, rng)
            more, left = plan(rest, next_send_day(now.date()), start_t, base + [p["_row"] for p in picks], contacts, now, rng)
            picks = picks + more
        else:
            base, picks, left = repack_plan(cands, queue, contacts, now, start_t, rng, day0)
        skipped += [{"account": c["account"], "to": c["to"][0], "company": c["company"], "subject": c["subject"], "ignored": False,
                     "reason": f"no room in the next {HORIZON} send days ({SEND_START} to {SEND_END} window full)"} for c in left]
        if not dry:
            mailer.save_queue(base + [p["_row"] for p in picks])
            if queue_rows is None:
                mailer.try_label(mailer.label_drafts, [(p["_row"]["to"], p["_row"]["subject"]) for p in picks])
            save_json(REPORT, {"date": now.date().isoformat(), "generated": now.isoformat(timespec="seconds"), "window": day0.isoformat(),
                               "queued": [{k: p["_row"][k] for k in ("send_at", "account", "to", "company", "kind")} for p in picks], "not_queued": skipped})
    finally:
        if fh:
            fh.close()
    return picks, skipped


def report(picks, skipped, dry, contacts=None):
    contacts = contacts or {c["email"].strip().lower(): c for c in read_csv("recruiters.csv")}
    print(("DRY RUN: nothing written. " if dry else "") + f"{len(picks)} draft(s) " + ("would be queued" if dry else "queued") + ":")
    for p in sorted(picks, key=lambda p: p["send_at"]):
        typ = "day-7 follow-up" if p.get("kind") == "followup" else "first email"
        who = TYPE_NAMES.get(rank(contacts.get(p["to"][0])), "contact")
        print(f"  {p['send_at'].astimezone(TZ):%a %Y-%m-%d %H:%M} | {p['account']:<22} | {p['to'][0]:<38} | {p['company']} | {who} | {typ}")
    per = collections.Counter((p["send_at"].astimezone(TZ).date(), p["account"]) for p in picks)
    print("\nPer day and account:")
    for day in sorted({d for d, _ in per}):
        print(f"  {day:%a %Y-%m-%d}: " + ", ".join(f"{a} {per[(day, a)]}" for a in mailer.ACCOUNTS))
    shown = [x for x in skipped if not x.get("ignored")]
    print(f"\nNOT QUEUED (needs manual send): {len(shown)} (plus {len(skipped) - len(shown)} non-outreach drafts left alone)")
    for x in shown:
        print(f"  {x['account']} | {x['to']} | {x['company'] or '-'} | {x['subject'] or '(no subject)'} | {x['reason']}")


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=SEND_START)
    ap.add_argument("--date")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--asap", action="store_true")
    ap.add_argument("--today", action="store_true")
    ap.add_argument("--repack", action="store_true")
    ap.add_argument("--confirm", action="store_true")
    a = ap.parse_args(argv)
    if not a.dry_run and not a.confirm and not settings.get("auto_queue"):
        print("auto_queue is off in settings.json, so nothing was queued. Review the drafts in Gmail, then queue them with: python scripts/queue_all.py --confirm (use --dry-run to preview)")
        return
    picks, skipped = run(a.start, a.date, a.dry_run, asap=a.asap, today=a.today, repack=a.repack)
    report(picks, skipped, a.dry_run)
    if not a.dry_run:
        refresh_vault()


if __name__ == "__main__":
    main(sys.argv[1:])
