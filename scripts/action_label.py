import datetime
import email
import email.policy
import faulthandler
import fcntl
import os
import re
import sys
from email.utils import parseaddr, parsedate_to_datetime

import board
import me
import detect
import mailer
from common import load_json, norm, path, read_csv, save_json
from track import AUTO_REPLY

LABEL = "Recruiting - Action"
STORE = "data/action_labels.json"
REPLIED = "Recruiting - Replied"
REPLIED_STORE = "data/replied_labels.json"
REPLIED_DAYS = {"light": 2, "full": 3, "backfill": 120}
LOCK = "data/action_label.lock"
STALL = 900
FREEMAIL = {"gmail.com", "googlemail.com", "yahoo.com", "outlook.com", "hotmail.com", "live.com", "icloud.com", "me.com", "aol.com", "proton.me", "protonmail.com"} | ({me.SCHOOL_DOMAIN, "student." + me.SCHOOL_DOMAIN} if me.SCHOOL_DOMAIN else set())
KEYWORDS = re.compile(r"assessment|coding (challenge|test|exercise)|hackerrank|codesignal|codility|hirevue|karat|take[- ]home|interview|schedul|availability|"
                      r"phone screen|recruiter (screen|call|chat)|background check|verify your (email|identity|account)|webinar|complete your|action (required|needed)|next round", re.I)
SKIP = re.compile(r"verification code|security code|one[- ]time (pass)?code|\botp\b|passcode|your code|sign[- ]in code|job alert|jobs? (for you|you may|matching)|new jobs|"
                  r"recommended jobs|newsletter|digest|receipt|invoice|order (confirm|#)|payment|unsubscribe|delivery status|undeliver|delayed|not delivered", re.I)
BOUNCE = re.compile(r"mailer-daemon|postmaster|mail-?delivery", re.I)
FIELDS = "FROM SUBJECT DATE AUTO-SUBMITTED X-AUTOREPLY X-AUTORESPOND"


def context():
    me = {board.address(a) for a in mailer.ACCOUNTS}
    contacts, domains, outreach, emails = set(), {}, set(), {}
    for r in read_csv("recruiters.csv"):
        e = (r.get("email") or "").strip().lower()
        if "@" not in e:
            continue
        if r.get("sent_date") or r.get("last_contacted") or r.get("status") in ("replied", "talking"):
            contacts.add(board.address(e))
        if r.get("sent_date"):
            outreach.add(board.address(e))
        emails[board.address(e)] = (r.get("company") or "").strip()
        d = e.split("@")[1]
        if d not in FREEMAIL and not detect.is_ats(e):
            domains.setdefault(d, r.get("company", ""))
    names = {r.get("company", "") for r in read_csv("applications.csv")} | {r.get("company", "") for r in read_csv("roles.csv")}
    vault = os.path.join(me.VAULT, "Companies")
    for n in names:
        f = os.path.join(vault, n + ".md")
        if n and os.path.exists(f):
            hit = re.search(r"(?m)^domain:\s*\"?([a-z0-9.-]+\.[a-z]+)", open(f, encoding="utf-8").read())
            if hit and hit.group(1) not in FREEMAIL:
                domains.setdefault(hit.group(1), n)
    companies = {norm(n) for n in names if len(norm(n)) >= 3}
    return {"me": me, "contacts": contacts, "domains": domains, "companies": companies, "outreach": outreach, "emails": emails}


def classify(sender, display, subject, auto, ctx):
    a = (sender or "").strip().lower()
    if "@" not in a or board.address(a) in ctx["me"]:
        return ""
    local, dom = a.split("@", 1)
    subject = " ".join((subject or "").split())
    if auto or BOUNCE.search(local) or AUTO_REPLY.search(subject) or board.AWAY.search(subject) or SKIP.search(subject):
        return ""
    if board.address(a) in ctx["contacts"] and not board.AUTO.search(local):
        return "reply from a contact"
    if not KEYWORDS.search(subject):
        return ""
    for d, company in ctx["domains"].items():
        if dom == d or dom.endswith("." + d):
            return f"{company or d}: recruiting mail"
    if detect.is_ats(a):
        text = " " + norm(f"{display} {subject}") + " "
        hit = next((c for c in sorted(ctx["companies"], key=len, reverse=True) if f" {c} " in text), "")
        if hit:
            return f"{hit}: assessment or scheduling"
    return ""


def drops(entries, open_threads, scan_day, replied):
    out = {}
    for k, e in entries.items():
        if k in replied:
            out[k] = "you replied"
        elif open_threads is not None and e.get("source") == "item" and k not in open_threads:
            out[k] = "action item done"
        elif open_threads is not None and e.get("source") == "rule" and scan_day and k not in open_threads and (e.get("date") or "")[:10] < scan_day:
            out[k] = "daily scan found nothing to do"
    return out


def parse(data):
    out = []
    for part in data or []:
        if not isinstance(part, tuple):
            continue
        meta = part[0].decode(errors="replace")
        uid, th = re.search(r"UID (\d+)", meta), re.search(r"X-GM-THRID (\d+)", meta)
        labels = re.search(r"X-GM-LABELS \((.*?)\)", meta)
        msg = email.message_from_bytes(part[1], policy=email.policy.default)
        try:
            name, addr = parseaddr(str(msg.get("From", "")))
            subject = str(msg.get("Subject", ""))
            when = parsedate_to_datetime(str(msg.get("Date"))).astimezone().isoformat() if msg.get("Date") else ""
        except Exception:
            name, addr, subject, when = "", "", "", ""
        auto = str(msg.get("Auto-Submitted", "")).lower().startswith("auto-replied") or bool(msg.get("X-Autoreply") or msg.get("X-Autorespond"))
        out.append({"uid": uid.group(1) if uid else "", "thrid": th.group(1) if th else "", "draft": "\\Draft" in (labels.group(1) if labels else ""),
                    "from": addr.lower(), "name": name, "subject": subject, "date": when, "auto": auto})
    return out


def heads(m, uids):
    out = []
    for i in range(0, len(uids), 200):
        _, data = m.uid("FETCH", ",".join(uids[i:i + 200]), f"(UID X-GM-THRID X-GM-LABELS BODY.PEEK[HEADER.FIELDS ({FIELDS})])")
        out += parse(data)
    return [h for h in out if h["uid"] and not h["draft"]]


def thread(m, thrid):
    return heads(m, mailer.search(m, "X-GM-THRID", thrid))


def answered(msgs, me):
    return bool(msgs) and board.address(max(msgs, key=lambda h: int(h["uid"]))["from"]) in me


def store(m, uids, sign, label=LABEL):
    if uids:
        typ, _ = m.uid("STORE", ",".join(uids), sign + "X-GM-LABELS", f'("{label}")')
        if typ != "OK":
            raise RuntimeError(f"could not {sign} label on uids {uids}")


def ensure(m, label=LABEL):
    _, data = m.list()
    if not any(f'"{label}"' in (x.decode(errors="replace") if isinstance(x, bytes) else str(x)) for x in data or []):
        m.create(f'"{label}"')


def real_reply(h, ctx):
    a = (h["from"] or "").strip().lower()
    if "@" not in a or board.address(a) in ctx["me"] or h["auto"]:
        return False
    subject = " ".join((h["subject"] or "").split())
    return not (BOUNCE.search(a.split("@")[0]) or board.AUTO.search(a.split("@")[0]) or AUTO_REPLY.search(subject) or board.AWAY.search(subject) or SKIP.search(subject))


def company_for(addr, ctx):
    a = (addr or "").strip().lower()
    if "@" not in a:
        return ""
    name = ctx["emails"].get(board.address(a), "")
    if not name:
        dom = a.split("@", 1)[1]
        if dom in FREEMAIL or detect.is_ats(a):
            return ""
        for d, company in ctx["domains"].items():
            if dom == d or dom.endswith("." + d):
                name = company
                break
        if not name:
            parts = dom.split(".")
            name = parts[-2].title() if len(parts) >= 2 else ""
    return re.sub(r'[\\/"]', " ", name).strip()[:60]


def company_label(name):
    return f"{REPLIED}/{name}"


def replied_pass(account, days, ctx, entries, now):
    added = []
    m = mailer.connect(account)
    try:
        ensure(m, REPLIED)
        mailer.select(m, "\\All", readonly=False)
        agent = {h["thrid"] for h in heads(m, mailer.search(m, "X-GM-LABELS", f'"{mailer.LABEL}"'))}
        since = (now - datetime.timedelta(days=days)).strftime("%d-%b-%Y")
        crit = ["SINCE", since] + [x for a in mailer.ACCOUNTS for x in ("NOT", "FROM", f'"{a}"')]
        for k in [k for k, e in entries.items() if k.startswith(account + "|") and board.address(e["from"]) not in ctx["outreach"] and k.split("|", 1)[1] not in agent]:
            gone = [x["uid"] for x in thread(m, k.split("|", 1)[1])]
            store(m, gone, "-", REPLIED)
            if entries[k].get("company"):
                store(m, gone, "-", company_label(entries[k]["company"]))
            entries.pop(k)
        todo = [k for k, e in entries.items() if k.startswith(account + "|") and "company" not in e][:60]
        for k in todo:
            name = company_for(entries[k].get("from"), ctx)
            if name:
                ensure(m, company_label(name))
                store(m, [x["uid"] for x in thread(m, k.split("|", 1)[1]) if real_reply(x, ctx)], "+", company_label(name))
            entries[k]["company"] = name
        for h in heads(m, mailer.search(m, *crit)):
            k = f"{account}|{h['thrid']}"
            if k in entries or not real_reply(h, ctx) or (board.address(h["from"]) not in ctx["outreach"] and h["thrid"] not in agent):
                continue
            fresh = [x["uid"] for x in thread(m, h["thrid"]) if real_reply(x, ctx)]
            store(m, fresh, "+", REPLIED)
            name = company_for(h["from"], ctx)
            if name:
                ensure(m, company_label(name))
                store(m, fresh, "+", company_label(name))
            entries[k] = {"from": h["from"], "subject": h["subject"], "date": h["date"], "added": now.isoformat(timespec="seconds"), "company": name}
            added.append(k)
    finally:
        try:
            m.logout()
        except Exception:
            pass
    return added


def to_thrid(gmail_id):
    try:
        return str(int(gmail_id, 16))
    except (TypeError, ValueError):
        return ""


def account_pass(account, days, items, entries, ctx, scan_day, seen_day, now, full):
    added, removed, skipped = [], [], []
    m = mailer.connect(account)
    try:
        ensure(m)
        mailer.select(m, "\\All", readonly=False)
        since = (now - datetime.timedelta(days=days)).strftime("%d-%b-%Y")
        crit = ["SINCE", since] + [x for a in mailer.ACCOUNTS for x in ("NOT", "FROM", f'"{a}"')]
        want = {}
        for h in heads(m, mailer.search(m, *crit)):
            why = classify(h["from"], h["name"], h["subject"], h["auto"], ctx)
            if why:
                want.setdefault(h["thrid"], dict(h, why=why, source="rule"))
        for key, it in items.items():
            th = to_thrid(it.get("thread"))
            if th:
                want[th] = dict(want.get(th, {}), source="item", why=f"action item: {it.get('text', '')[:80]}", item=key)
        mine = {k.split("|", 1)[1]: e for k, e in entries.items() if k.startswith(account + "|")}
        replied, open_threads = set(), (set() if full else None)
        for th in set(want) | set(mine):
            msgs = thread(m, th)
            if not msgs:
                continue
            k = f"{account}|{th}"
            if answered(msgs, ctx["me"]):
                replied.add(k)
                continue
            if full and th in want and want[th]["source"] == "item":
                open_threads.add(k)
            if th in want and k not in entries and want[th]["source"] == "rule" and seen_day and (want[th].get("date") or "")[:10] < seen_day:
                skipped.append((k, want[th]))
            elif th in want and k not in entries:
                inbound = [h["uid"] for h in msgs if board.address(h["from"]) not in ctx["me"]]
                store(m, inbound, "+")
                first = max(msgs, key=lambda h: int(h["uid"]))
                entries[k] = {"source": want[th]["source"], "why": want[th]["why"], "item": want[th].get("item", ""), "subject": want[th].get("subject") or first["subject"],
                              "from": want[th].get("from") or first["from"], "date": want[th].get("date") or first["date"], "added": now.isoformat(timespec="seconds")}
                added.append(k)
            elif th in want and want[th]["source"] == "item":
                entries[k].update(source="item", item=want[th].get("item", ""))
        for k, why in drops({k: e for k, e in entries.items() if k.startswith(account + "|")}, open_threads, scan_day, replied).items():
            store(m, [h["uid"] for h in thread(m, k.split("|", 1)[1])], "-")
            removed.append((k, why))
            entries.pop(k, None)
    finally:
        try:
            m.logout()
        except Exception:
            pass
    return added, removed, skipped


def run(mode, days):
    if not mailer.ACCOUNTS:
        print(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {mode}: no Gmail account in settings.json, nothing to label")
        return 0
    faulthandler.dump_traceback_later(STALL, exit=True)
    lock = open(path(LOCK), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {mode}: another label pass is running")
        return 0
    now = datetime.datetime.now().astimezone()
    ctx = context()
    entries = load_json(STORE, {})
    items = {}
    scan_day = ""
    seen_day = load_json("data/action_scan.json", {}).get("date", "")
    if mode != "light":
        items = {k: x for k, x in load_json(board.STORE, {}).items() if x.get("status") == "open" and x.get("thread")}
        for e, c in load_json("data/conversations.json", {}).items():
            if c.get("last_from") == "them" and c.get("thread_id") and not board.AUTO.search(e.split("@")[0]) and not board.AWAY.search(c.get("subject", "")):
                items.setdefault(f"reply|{e}", {"thread": c["thread_id"], "text": f"reply due: {c.get('subject', '')}"})
        scan = load_json("data/action_scan.json", {})
        scan_day = scan.get("date", "") if scan.get("date") == now.date().isoformat() else ""
    errors, added, removed, skipped = 0, [], [], []
    for account in mailer.ACCOUNTS:
        try:
            a, r, sk = account_pass(account, days, items, entries, ctx, scan_day, seen_day, now, mode != "light")
            added += a
            removed += r
            skipped += sk
        except Exception as e:
            errors += 1
            print(f"{now:%Y-%m-%d %H:%M:%S} {mode}: {account} failed: {e!r}")
        save_json(STORE, entries)
    replied, new_replied = load_json(REPLIED_STORE, {}), []
    for account in mailer.ACCOUNTS:
        try:
            new_replied += replied_pass(account, REPLIED_DAYS[mode], ctx, replied, now)
        except Exception as e:
            errors += 1
            print(f"{now:%Y-%m-%d %H:%M:%S} {mode}: {account} {REPLIED} failed: {e!r}")
        save_json(REPLIED_STORE, replied)
    print(f"{now:%Y-%m-%d %H:%M:%S} {mode}: {REPLIED}: labeled {len(new_replied)} thread(s), {len(replied)} carry the label")
    print(f"{now:%Y-%m-%d %H:%M:%S} {mode}: labeled {len(added)} thread(s), removed {len(removed)}, {len(entries)} carry the label")
    for k, why in removed:
        print(f"  removed {k}: {why}")
    if mode == "backfill":
        print(f"  threads with the label now: {len(entries)}")
        rows = sorted((e | {"key": k} for k, e in entries.items()), key=lambda e: e.get("date", ""), reverse=True)
        for e in rows[:10]:
            print(f"  {e['date'][:16]} | {e['key'].split('|')[0]} | {e['from']} | {e['subject'][:70]} | {e['why']}")
        for k, w in skipped:
            print(f"  not labeled (rule match, not on today's action list): {w.get('date', '')[:16]} | {k.split('|')[0]} | {w.get('from')} | {w.get('subject', '')[:70]}")
    return 1 if errors else 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "light"
    if mode not in ("light", "full", "backfill"):
        sys.exit("usage: action_label.py light|full|backfill")
    sys.exit(run(mode, {"light": 2, "full": 3, "backfill": 14}[mode]))
