import datetime
import hashlib
import os
import re

import me
from common import load_json, norm, read_csv, save_json, save_state, state, today

STORE = "data/action_items.json"
NOTE = "Action Items.md"
CAP = 7
LABEL = {"assessment": "assessment", "questions": "form", "scheduling": "interview to schedule", "interview_confirm": "interview to confirm", "take_home": "take-home",
         "form": "form", "background": "background check", "reference": "references", "offer_deadline": "offer decision",
         "reply": "reply owed", "interview": "interview", "thanks": "thank-you note", "starred": "starred email", "task": "task"}
AUTO = re.compile(r"no-?reply|do-?not-?reply|notification|newsletter|alerts?@|mailer|automated|autoreply|auto-reply", re.I)
AWAY = re.compile(r"^(automatic reply|auto(matic)?[- ]?reply|out of (the )?office|accepted|declined|tentative|canceled|invitation)\b", re.I)


def link(thread):
    return f"https://mail.google.com/mail/?authuser={me.APPS}#all/{thread}" if thread else ""


def mark(key):
    return "ai-" + hashlib.sha1(key.encode()).hexdigest()[:8]


def day_of(text):
    try:
        return datetime.date.fromisoformat(str(text or "")[:10])
    except ValueError:
        return None


def left_of(x, day):
    d = day_of(x.get("deadline"))
    return (d - day).days if d else None


def waited(x, day):
    d = day_of(x.get("since")) or day_of(x.get("first_seen"))
    return max(0, (day - d).days) if d else 0


def order(x, day):
    left = left_of(x, day)
    return (left is None, left if left is not None else 0, -waited(x, day), x["text"])


def when(x, day):
    left = left_of(x, day)
    if left is None:
        n = waited(x, day)
        return "waiting since today" if n == 0 else f"waiting {n} day{'s' * (n != 1)}"
    noun = "happens" if x["type"] == "interview" or x.get("event") else "due"
    if left <= 2:
        return {2: f"{noun.upper()} IN 2 DAYS", 1: f"{noun.upper()} TOMORROW", 0: f"{noun.upper()} TODAY"}.get(left, f"WAS {noun.upper()} {x['deadline'][:10]}")
    return f"{noun} {datetime.date.fromisoformat(x['deadline'][:10]):%b} {day_of(x['deadline']).day}, {left} days left"


def describe(x, day):
    who = f"{x['who']} ({x['company']})" if x.get("who") and x.get("company") else x.get("who") or x.get("company") or "Unknown"
    return ("[check] " if x.get("check") else "") + f"{who}: {x['text']} | {LABEL.get(x['type'], x['type'])} | {when(x, day)}"


def candidates(actions, convos, events, stars, apps, confirmations, now, people=()):
    import brief
    from track import email_ids
    day, out = now.date(), {}
    threads = set()
    for mid, a in actions.items():
        dl = day_of(a.get("deadline"))
        ev = None if dl else brief.event_date(a, day)
        thread = a.get("thread_id") or mid
        out[f"action|{mid}"] = {"type": a.get("kind") or "task", "company": a.get("company", ""), "who": a.get("who", ""), "text": a.get("todo", ""), "deadline": (dl or ev or ""),
                                "event": bool(ev), "thread": thread, "email": a.get("email", ""), "since": a.get("date", ""), "check": bool(a.get("check"))}
        threads.add(thread)
    for email, c in convos.items():
        if c.get("last_from") != "them" or AUTO.search(email.split("@")[0]) or AWAY.search(c.get("subject", "")) or c.get("thread_id") in threads:
            continue
        out[f"reply|{email}|{c.get('last_date', '')[:16]}"] = {"type": "reply", "company": c.get("company", ""), "who": c.get("name") or email, "text": f"answer \"{c.get('subject') or 'their message'}\"",
                                                               "deadline": "", "thread": c.get("thread_id", ""), "since": c.get("last_date", ""), "email": email, "check": bool(c.get("check"))}
    talked = {x["thread"] for x in out.values()}
    for p in people:
        if not p.get("message_id") or p.get("thread_id") in talked or AUTO.search(p.get("email", "").split("@")[0]) or AWAY.search(p.get("subject", "")):
            continue
        out[f"person|{p['message_id']}"] = {"type": "reply", "company": p.get("company", ""), "who": p.get("name") or p.get("email", ""), "text": p.get("todo") or f"answer \"{p.get('subject') or 'their message'}\"",
                                            "deadline": p.get("deadline", ""), "thread": p.get("thread_id") or p["message_id"], "since": p.get("date", ""), "email": p.get("email", ""), "check": bool(p.get("check"))}
    for e in events:
        start, end = datetime.datetime.fromisoformat(e["start"]), datetime.datetime.fromisoformat(e["end"])
        if e.get("status") == "cancelled" or not e.get("interview", True):
            continue
        if now <= end and (start.date() - day).days <= 7:
            out[f"interview|{e['event_id']}|{e['start'][:10]}"] = {"type": "interview", "company": e.get("company", ""), "who": e.get("who", ""), "text": f"{e['title']} at {start.hour % 12 or 12}:{start:%M %p}",
                                                                  "deadline": start.date(), "thread": e.get("thread_id", ""), "since": "", "url": e.get("link", ""), "check": bool(e.get("check"))}
        if end < now <= end + datetime.timedelta(hours=24) and not e.get("thanked"):
            out[f"thanks|{e['event_id']}|{e['start'][:10]}"] = {"type": "thanks", "company": e.get("company", ""), "who": e.get("who", ""), "text": f"send a thank-you note for {e['title']}",
                                                               "deadline": (end + datetime.timedelta(hours=24)).date(), "thread": e.get("thread_id", ""), "since": e["end"], "email": e.get("email", ""), "url": e.get("link", "")}
    logged = {i for a in apps for i in email_ids(a)}
    for s in stars:
        mid = s.get("message_id", "")
        if not mid or mid in logged or s.get("thread_id", mid) in threads or s.get("resolved") or s.get("ignore") or confirmations.get(mid, {}).get("ignored"):
            continue
        out[f"starred|{mid}"] = {"type": "starred", "company": s.get("company", ""), "who": "", "text": s.get("todo") or f"starred: {s.get('subject', '')}", "deadline": s.get("deadline", ""),
                                 "thread": s.get("thread_id") or mid, "since": s.get("date", ""), "check": True}
    for x in out.values():
        x["deadline"] = x["deadline"].isoformat() if isinstance(x["deadline"], datetime.date) else x["deadline"]
    return out


def address(e):
    local, _, dom = (e or "").strip().lower().partition("@")
    return local.replace(".", "").split("+")[0] + "@" + dom


def stamp(text):
    try:
        return datetime.datetime.fromisoformat(str(text)).astimezone()
    except ValueError:
        return None


def replied(x, sent):
    if x["type"] == "interview":
        return False
    base = stamp(x.get("since") or x.get("first_seen"))
    for m in sent:
        if not m.get("date") or not base:
            continue
        when, start = stamp(m["date"]), base
        if len(str(m["date"])) <= 10 or len(str(x.get("since") or "")) <= 10:
            when, start = when.date(), base.date()
        if when < start:
            continue
        if (x.get("thread") and m.get("thread_id") == x["thread"]) or (x.get("email") and address(m.get("to")) == address(x["email"])):
            return True
    return False


def update(store, found, ticked, sent, gone, now):
    day, moved = now.date(), []
    for k, f in found.items():
        if k not in store:
            store[k] = dict(f, first_seen=day.isoformat(), status="open")
            moved.append(("new", k))
        elif store[k]["status"] == "open":
            store[k].update({n: v for n, v in f.items() if v not in ("", None) or n in ("deadline", "check")})

    def close(x, status, why):
        x.update(status=status, closed=day.isoformat(), reason=why)
    for k, x in store.items():
        if x["status"] != "open":
            continue
        left = left_of(x, day)
        if mark(k) in ticked:
            close(x, "done", "ticked in Obsidian")
        elif replied(x, sent):
            close(x, "done", "you replied")
        elif k in gone:
            close(x, "done", gone[k])
        elif x["type"] == "interview" and (k not in found or left < 0):
            close(x, "done", "interview over" if left < 0 else "no longer on the calendar")
        elif left is not None and left < 0 or x["type"] == "thanks" and k not in found and left == 0:
            close(x, "missed", "deadline passed")
        if x["status"] != "open":
            moved.append((x["status"], k))
    return moved


def vanished(store, actions, convos, stars, stars_read, apps, scan=None):
    from track import email_ids
    out, starred = {}, {s.get("message_id") for s in stars if not (s.get("resolved") or s.get("ignore"))}
    logged = {i for a in apps for i in email_ids(a)}
    scan = scan or {}
    done = {d["message_id"]: d.get("reason") or "completed or confirmed by a later email" for d in scan.get("done", []) if d.get("message_id")}
    thanked = {f"thanks|{e['event_id']}|{e['start'][:10]}" for e in scan.get("events", []) if e.get("thanked")}
    newer = {p.get("thread_id"): p.get("message_id") for p in scan.get("people", [])}
    for k, x in store.items():
        if x["status"] != "open":
            continue
        kind, _, rest = k.partition("|")
        if rest in done:
            out[k] = done[rest]
        elif k in thanked:
            out[k] = "thank-you sent"
        elif kind == "person" and newer.get(x["thread"], rest) != rest:
            out[k] = "replaced by a newer message"
        elif kind == "action" and rest not in actions:
            out[k] = "completed or confirmed by a later email"
        if kind == "reply":
            c = convos.get(rest.split("|")[0], {})
            if c.get("last_from") == "me":
                out[k] = "you replied"
            elif c and c.get("last_date", "")[:16] != rest.split("|")[1]:
                out[k] = "replaced by a newer message"
        if kind == "starred" and (rest in logged or stars_read and rest not in starred):
            out[k] = "the application is logged" if rest in logged else "unstarred or resolved"
    return out


def open_items(store, day):
    return sorted((x for x in store.values() if x["status"] == "open"), key=lambda x: order(x, day))


def section(store, day):
    items = open_items(store, day)
    out = []
    for x in items[:CAP]:
        out.append("- " + describe(x, day) + (f" | {link(x.get('thread')) or x.get('url')}" if x.get("thread") or x.get("url") else ""))
    if len(items) > CAP:
        out.append(f"+{len(items) - CAP} more: Action Items note ({NOTE} in the vault)")
    out += [f"- MISSED: {x.get('who') or x.get('company') or 'Unknown'}: {x['text']} | was due {x['deadline']} | {link(x.get('thread')) or x.get('url', '')}".rstrip(" |") for x in store.values() if x["status"] == "missed" and not x.get("missed_shown")]
    return (out if items else ["Nothing needs you today."] + out)


def ticked_marks(text):
    return set(re.findall(r"(?m)^- \[[xX]\].*\^(ai-[0-9a-f]{8})\b", text))


def note_text(store, day, company_note):
    def row(k, x, box):
        name = company_note(x.get("company"))
        who = " ".join(p for p in (x.get("who"), f"[[{name}]]" if name else x.get("company") if x.get("company") != x.get("who") else "") if p) or "Unknown"
        bits = [LABEL.get(x["type"], x["type"]) + (", check" if x.get("check") else ""), f"deadline {x['deadline']}" if x.get("deadline") else "no deadline",
                f"first seen {x['first_seen']}", "open" if x["status"] == "open" else f"{x['status']} {x['closed']}: {x['reason']}"]
        url = link(x.get("thread")) or x.get("url", "")
        text = re.sub(r"[\[\]]", "", " ".join(str(x["text"]).split()))
        return f"- [{box}] {who}: {text} | " + " | ".join(bits) + (f" | [email]({url})" if url else "") + f" ^{mark(k)}"
    live = sorted(((k, x) for k, x in store.items() if x["status"] == "open"), key=lambda kx: order(kx[1], day))
    shut = sorted(((k, x) for k, x in store.items() if x["status"] != "open" and (day - day_of(x["closed"])).days <= 14), key=lambda kx: kx[1]["closed"], reverse=True)
    return ("---\ntype: action-items\n---\n\n# Action Items\n\nTick a box to close an item; the next run picks it up. Rebuilt every run.\n\n## Open (" + str(len(live)) + ")\n\n"
            + ("\n".join(row(k, x, " ") for k, x in live) or "Nothing needs you today.") + "\n\n## Closed in the last 14 days\n\n"
            + ("\n".join(row(k, x, "x") for k, x in shut) or "None.") + "\n")


def problems(scan, day):
    out = []
    if scan.get("date") != day.isoformat():
        out.append("the inbox was not scanned for action items today; the list is carried over from before")
        return out
    for k, label in (("actions_complete", "tasks and deadlines"), ("people_complete", "people waiting for a reply"), ("starred_complete", "starred emails"),
                     ("calendar_complete", "the calendar"), ("sent_complete", "your Sent folder")):
        if scan.get(k) is not True or k == "sent_complete" and any(not stamp(m.get("date")) or not m.get("thread_id") for m in scan.get("sent", [])):
            out.append(f"{label} could not be fully read today, so items there may be out of date")
    return out


def run(now=None):
    import vault
    from track import CONFIRMATIONS
    now = now or datetime.datetime.now().astimezone()
    day = now.date()
    store, scan = load_json(STORE, {}), load_json("data/action_scan.json", {})
    f = os.path.join(vault.VAULT, NOTE)
    old = open(f, encoding="utf-8").read() if os.path.exists(f) else ""
    actions, convos, apps = load_json("data/actions.json", {}), load_json("data/conversations.json", {}), read_csv("applications.csv")
    stars = load_json("data/stars_seen.json", {}).get("starred", [])
    found = candidates(actions, convos, scan.get("events", []), stars, apps, load_json(CONFIRMATIONS, {}), now, scan.get("people", []))
    if scan.get("date") != day.isoformat() or scan.get("calendar_complete") is not True:
        found.update({k: x for k, x in store.items() if x["type"] in ("interview", "thanks") and x["status"] == "open" and k not in found})
    gone = vanished(store, actions, convos, stars, scan.get("date") == day.isoformat() and scan.get("starred_complete") is True, apps, scan)
    moved = update(store, found, ticked_marks(old), scan.get("sent", []), gone, now)
    closed = {k.partition("|")[2] for k, x in store.items() if k.startswith("action|") and x["status"] != "open"}
    if closed & set(actions):
        save_json("data/actions.json", {k: v for k, v in actions.items() if k not in closed})
    names = {norm(os.path.splitext(n)[0]): os.path.splitext(n)[0] for n in (os.listdir(os.path.join(vault.VAULT, "Companies")) if os.path.isdir(os.path.join(vault.VAULT, "Companies")) else []) if n.endswith(".md")}
    text = note_text(store, day, lambda c: names.get(norm(c or "")) or next((v for k, v in names.items() if c and norm(c).startswith(k + " ")), ""))
    if text != old:
        tmp = f + ".tmp"
        open(tmp, "w", encoding="utf-8").write(text)
        os.replace(tmp, f)
    save_json(STORE, store)
    s = state()
    s["action_problems"] = problems(scan, day)
    save_state(s)
    print(f"Action items: {len(open_items(store, day))} open, {sum(m == 'new' for m, _ in moved)} new, {sum(m != 'new' for m, _ in moved)} closed")
    return store


def mark_shown(keys):
    store = load_json(STORE, {})
    for k in keys:
        if k in store:
            store[k]["missed_shown"] = True
    save_json(STORE, store)
