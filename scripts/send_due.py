import concurrent.futures
import datetime
import faulthandler
import fcntl
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import random
import re

import mailer
import me
from common import (UNVALIDATED, extra_company, CONTACT_COLS, INBOX1, SEND_END, SEND_START, contact_banned, load_json, next_send_day, norm, override_name, path, read_csv, send_allowed,
                    suppressed, write_csv)

OVERDUE = datetime.timedelta(minutes=15)
SEND_GAP = (45, 75)
DONE = {"sent", "followup_sent", "followup_drafted", "replied", "bounced", "suppressed", "talking"}


STALL = 300
LOOKAHEAD = 420


def say(msg):
    print(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


UNTIL = [0.0]


def alive(extra=0):
    UNTIL[0] = max(UNTIL[0], time.monotonic() + STALL + extra)
    faulthandler.dump_traceback_later(UNTIL[0] - time.monotonic(), exit=True)


class Context:
    def __init__(self, rows, contacts, sup, halt=""):
        self.rows = rows
        self.contacts = {c["email"].strip().lower(): c for c in contacts}
        self.sup_emails, self.sup_companies = sup
        self.halt = halt or ""

    def sent_today(self, day, account=None, company=None):
        seen = set()
        for r in self.rows:
            if r["status"] == "sent" and r["sent_at"][:10] == day.isoformat():
                if (account is None or r["account"] == account) and (company is None or override_name(r["company"]) == company):
                    seen.add((r["to"], r["kind"]))
        for c in self.contacts.values():
            if (c.get("sent_date") or "")[:10] == day.isoformat():
                acct = c.get("draft_account") or me.OUTREACH
                if (account is None or acct == account) and (company is None or override_name(c["company"]) == company):
                    seen.add((c["email"].strip().lower(), "first"))
        return len(seen)


def paused_all(halt):
    return "blocked" in halt.lower() or "suspended" in halt.lower()


def rolled(send_at, day):
    at = send_at.timetz() if send_at.time() < datetime.time.fromisoformat(SEND_END) else datetime.time.fromisoformat(SEND_START).replace(tzinfo=send_at.tzinfo)
    return datetime.datetime.combine(next_send_day(day), at).isoformat(timespec="seconds")


FOLLOWUP_END = datetime.time(20, 0)
FOLLOWUP_RETRIES = 3


def window_end(row, day, tz):
    return datetime.datetime.combine(day, FOLLOWUP_END if row["kind"] == "followup" else datetime.time.fromisoformat(SEND_END), tz)


def reschedule(rows, now, rng=random):
    late = [r for r in rows if r["status"] == "pending" and now - mailer.local(r["send_at"]) > OVERDUE]
    moved = []
    today_ok = set()
    if late and send_allowed(now.date()):
        ids = {id(r) for r in late}
        busy = [mailer.local(r["send_at"]) for r in rows if r["status"] in ("pending", "sending") and id(r) not in ids and mailer.local(r["send_at"]).date() == now.date()]
        opens = datetime.datetime.combine(now.date(), datetime.time.fromisoformat(SEND_START), now.tzinfo)
        t = max([now + datetime.timedelta(seconds=60), opens] + ([max(busy) + datetime.timedelta(seconds=rng.randint(*SEND_GAP))] if busy else []))
        for r in sorted(late, key=lambda r: (r["kind"] != "followup", mailer.local(r["send_at"]))):
            if t > window_end(r, now.date(), now.tzinfo):
                continue
            old = r["send_at"]
            r["send_at"], r["error"] = t.isoformat(timespec="seconds"), f"rescheduled from {old} (overdue, same-day window)"
            moved.append((r, old))
            today_ok.add(id(r))
            t += datetime.timedelta(seconds=rng.randint(*SEND_GAP))
    for r in late:
        if id(r) in today_ok:
            continue
        old, send_at = r["send_at"], mailer.local(r["send_at"])
        if r["kind"] == "followup":
            new = datetime.datetime.combine(next_send_day(now.date()), datetime.time.fromisoformat(SEND_START), send_at.tzinfo).isoformat(timespec="seconds")
        else:
            new = rolled(send_at, now.date())
        r["send_at"], r["error"] = new, f"rescheduled from {old} (overdue after the window or on a no-send day)"
        moved.append((r, old))
    return moved


def retry_failed(rows):
    out = []
    for r in rows:
        if r["status"] == "failed":
            m = re.match(r"retry (\d+)/", r["error"])
            n = int(m.group(1)) if m else 0
            if n < FOLLOWUP_RETRIES:
                r["status"], r["error"] = "pending", f"retry {n + 1}/{FOLLOWUP_RETRIES} after: {r['error']}"
                out.append(r)
            elif not r["error"].startswith("gave up"):
                r["error"] = f"gave up after {FOLLOWUP_RETRIES} retries: {r['error']}"
    return out


def evaluate(row, now, ctx):
    send_at = mailer.local(row["send_at"])
    force = row["force"] == "true"
    if not force and not send_allowed(send_at.date()):
        return "roll", rolled(send_at, send_at.date())
    if send_at > now:
        return "wait", f"due {send_at:%a %H:%M}"
    day = now.date()
    if not force and not send_allowed(day):
        return "roll", rolled(send_at, day)
    if not force and now > window_end(row, day, now.tzinfo):
        return "wait", "past today's send window; rescheduled on the next pass"
    to, co = row["to"].lower(), norm(row["company"])
    if contact_banned(row["company"], to):
        return "skipped", "past employer: never contacted"
    if to in ctx.sup_emails or any(co == s or co.startswith(s + " ") for s in ctx.sup_companies):
        return "skipped", "in suppression.csv"
    if ctx.halt and (row["kind"] == "first" or paused_all(ctx.halt)):
        return "wait", f"paused: {ctx.halt}"
    c = ctx.contacts.get(to)
    if c is None:
        return "skipped", "recipient not in recruiters.csv"
    if row["kind"] == "first" and c.get("source") in UNVALIDATED:
        return "wait", "email not validated by Apollo yet (data/validation_requests.json)"
    if row["kind"] == "first" and (c.get("sent_date") or c["status"] in DONE):
        return "skipped", f"already in the sent log (status {c['status']}, sent {c.get('sent_date') or '-'})"
    if row["kind"] == "followup" and c["status"] != "followup_drafted":
        return "skipped", f"follow-up no longer waiting (status {c['status']})"
    if any(r is not row and r["to"] == to and r["kind"] == row["kind"] and r["status"] in ("sent", "sending") for r in ctx.rows):
        return "skipped", "already sent from the queue"
    return "send", "ok"


def cancel_reason(draft_found, sent_before, replied):
    if not draft_found:
        return "draft no longer in Drafts (deleted before its send time)"
    if sent_before:
        return "recipient already has a sent message from one of your accounts"
    if replied:
        return "contact wrote to you after it was queued"
    return ""


def pre_send(found, sent_before, replied, thread):
    why = cancel_reason(found, sent_before, replied)
    if why:
        return "cancelled", why
    if thread:
        return "held", "cannot thread the follow-up reliably, not sent: " + thread
    return "send", "ok"


EXTRA_BOUNCE_STOP = 3


def extra_bounces(domain, day):
    n = 0
    for a in mailer.ACCOUNTS:
        m = mailer.connect(a)
        try:
            mailer.select(m, "\\All")
            n += len(mailer.search(m, "X-GM-RAW", f'"from:(mailer-daemon OR postmaster) after:{day:%Y/%m/%d} {domain}"'))
        finally:
            m.logout()
    return n


def bounce_stop(row, day, count, data=None):
    if row["kind"] != "first":
        return ""
    co, domain = extra_company(row["company"], day, data), row["to"].split("@")[-1]
    n = count(domain, day)
    if co:
        return f"{co} bounce stop: {n} bounces from {co} addresses today (more than {EXTRA_BOUNCE_STOP}); no more {co} sends today" if n > EXTRA_BOUNCE_STOP else ""
    return f"bounce hold: {n} bounce notice{'s' if n > 1 else ''} for {domain} today; held to the next send day" if n else ""


def live_checks(row):
    conns = {a: mailer.connect(a) for a in mailer.ACCOUNTS}
    try:
        _, _, msg = mailer.find_draft(conns[row["account"]], row["to"], row["subject"], row["gm_msgid"])
        sent = sum(mailer.sent_count(m, row["to"]) for m in conns.values())
        thread = mailer.thread_problem(conns[row["account"]], msg, row["to"]) if msg is not None and row["kind"] == "followup" else ""
        return (msg is not None, sent > (1 if row["kind"] == "followup" else 0), any(mailer.heard_from(m, row["to"]) for m in conns.values()), thread)
    finally:
        for m in conns.values():
            m.logout()


def record(row, outcome):
    rows = read_csv("recruiters.csv")
    c = next((r for r in rows if r["email"].strip().lower() == row["to"]), None)
    if c is None:
        return
    day = (row["sent_at"] or datetime.datetime.now().astimezone().isoformat())[:10]
    if outcome == "sent" and row["kind"] == "first" and c["status"] == "drafted":
        c.update(status="sent", sent_date=row["sent_at"], last_contacted=day, sent_from=row["account"])
    elif outcome == "sent" and row["kind"] == "followup" and c["status"] == "followup_drafted":
        c.update(status="followup_sent", last_contacted=day, sent_from=c.get("sent_from") or row["account"])
    elif outcome == "deleted" and row["kind"] == "first" and c["status"] == "drafted":
        c["status"] = "skipped"
    elif outcome == "deleted" and row["kind"] == "followup" and c["status"] == "followup_drafted":
        c.update(status="sent", followup_draft_id="skipped")
    else:
        return
    write_csv("recruiters.csv", CONTACT_COLS, rows)


def refresh_vault():
    try:
        import queue_all
        queue_all.refresh_vault()
    except Exception as e:
        say(f"vault refresh failed: {e!r}")


def preview(row):
    m = mailer.connect(row["account"])
    try:
        uid, gm, msg = mailer.find_draft(m, row["to"], row["subject"], row["gm_msgid"])
    finally:
        m.logout()
    if msg is None:
        return "draft not found"
    bad = mailer.problems(msg, row["account"], row["to"])
    page = msg.get_body(("html",))
    wrapped = len(mailer.WRAPPED.findall(page.get_content())) if page is not None else 0
    return "; ".join(bad) if bad else f"draft found (uid {uid}), {wrapped} google.com/url links would be unwrapped"


def deliver(row):
    m = mailer.connect(row["account"])
    try:
        uid, gm, msg = mailer.find_draft(m, row["to"], row["subject"], row["gm_msgid"])
        if msg is None:
            raise RuntimeError("draft not found in Drafts")
        bad = mailer.problems(msg, row["account"], row["to"])
        if bad:
            raise RuntimeError("; ".join(bad))
        out = mailer.build(msg, row["account"])
        row["message_id"], row["gm_msgid"] = out["Message-ID"], gm
        return m, uid, out
    except Exception:
        m.logout()
        raise


def finish(row, m, uid):
    try:
        if not mailer.in_sent(m, row["message_id"]):
            row["error"] = "sent but not yet seen in Sent; draft kept"
            return
        mailer.try_label(mailer.label_sent, m, row["message_id"])
        mailer.delete_draft(m, uid, row["gm_msgid"])
        row["error"] = ""
    except Exception as e:
        row["error"] = f"sent; draft not deleted: {e}"
    finally:
        m.logout()


def recover(row):
    m = mailer.connect(row["account"])
    try:
        if row["message_id"] and mailer.in_sent(m, row["message_id"], tries=1):
            row["status"], row["sent_at"] = "sent", row["sent_at"] or datetime.datetime.now().astimezone().isoformat(timespec="seconds")
            uid, gm, msg = mailer.find_draft(m, row["to"], row["subject"], row["gm_msgid"])
            if uid and gm == row["gm_msgid"]:
                mailer.delete_draft(m, uid, gm)
        else:
            row["status"], row["error"] = "failed", "interrupted before the message reached Sent"
    finally:
        m.logout()


def cleanup(rows, dry=False):
    done = False
    for row in rows:
        if row["status"] != "sent" or not row["gm_msgid"] or not row["message_id"] or not row["error"].startswith(("sent; draft not deleted", "sent but not yet seen")):
            continue
        if dry:
            say(f"DRY RUN would delete the already-sent draft to {row['to']} once its message is confirmed in Sent")
            continue
        m = mailer.connect(row["account"])
        try:
            if not mailer.in_sent(m, row["message_id"], tries=1):
                continue
            mailer.select(m, "\\Drafts")
            uids = mailer.search(m, "X-GM-MSGID", row["gm_msgid"])
            if len(uids) == 1:
                mailer.delete_draft(m, uids[0], row["gm_msgid"])
            row["error"] = ""
            done = True
            say(f"CLEANED the sent draft to {row['to']} ({row['company']}): message confirmed in Sent, that one draft deleted")
        except Exception as e:
            say(f"cleanup of the sent draft to {row['to']} failed: {e}")
        finally:
            m.logout()
    if done:
        mailer.save_queue(rows)
    return done


def save(rows, lock, row=None, outcome=None):
    with lock:
        mailer.save_queue(rows)
        if row is not None:
            record(row, outcome)


def claim(lock, pace):
    while True:
        with lock:
            wait = SEND_GAP[0] - (time.time() - pace[0])
            if wait <= 0:
                pace[0] = time.time()
                return
        time.sleep(wait)


def send_rows(pending, rows, ctx, dry, now, lock, pace):
    changed, last_real, last_sched = False, None, None
    for row in pending:
        alive()
        ahead = (mailer.local(row["send_at"]) - datetime.datetime.now().astimezone()).total_seconds()
        if not dry and row["status"] == "pending" and 0 < ahead <= LOOKAHEAD:
            alive(ahead)
            time.sleep(ahead)
        if not dry:
            now = datetime.datetime.now().astimezone()
        tag =f"{row['draft_id']} to {row['to']} ({row['company']}, {row['kind']}) from {row['account']} at {row['send_at']}"
        if row["status"] == "sending":
            if dry:
                say(f"DRY RUN would check Sent for interrupted send {tag}")
                continue
            recover(row)
            save(rows, lock)
            if row["status"] == "sent":
                save(rows, lock, row, "sent")
            changed = True
            say(f"{row['status'].upper()} (recovered) {tag} {row['error']}")
            continue
        action, why = evaluate(row, now, ctx)
        if action == "wait":
            say(f"waiting {tag}: {why}")
            continue
        if action == "roll":
            if dry:
                say(f"DRY RUN would ROLL {tag} to {why} (weekend or no-send day)")
                continue
            row["send_at"], row["error"] = why, f"rolled from {row['send_at']} (weekend or no-send day)"
            save(rows, lock)
            changed = True
            say(f"ROLLED {tag} to {why}: weekend or no-send day in data/no_send_days.json")
            continue
        if action == "send":
            try:
                stop = bounce_stop(row, now.date(), extra_bounces)
            except Exception as e:
                stop = ""
                say(f"BOUNCE CHECK FAILED {tag}: {e}; sent without the bounce stop")
            try:
                found, sent_before, replied, thread = live_checks(row) if not stop else (True, False, False, "")
            except Exception as e:
                say(f"CHECK FAILED {tag}: {e}; left pending, retried next pass")
                continue
            if stop.startswith("bounce hold"):
                row["send_at"], row["error"] = rolled(mailer.local(row["send_at"]), now.date()), stop
                if not dry:
                    save(rows, lock)
                changed = True
                say(f"HELD {tag}: {stop}")
                continue
            action, why = ("cancelled", stop) if stop else pre_send(found, sent_before, replied, thread)
        if dry:
            extra = ""
            if action == "send":
                try:
                    extra = " | " + preview(row)
                except Exception as e:
                    extra = f" | could not read the draft: {e}"
            say(f"DRY RUN would {'SEND' if action == 'send' else 'mark ' + action}: {tag} ({why}){extra}")
            if action == "send":
                row["status"], row["sent_at"] = "sent", now.isoformat(timespec="seconds")
            continue
        if action != "send":
            row["status"], row["error"] = action, why
            save(rows, lock)
            if action == "cancelled" and "deleted" in why:
                save(rows, lock, row, "deleted")
            changed = True
            say(f"{action.upper()} {tag}: {why}")
            continue
        if last_real is not None:
            wait = (mailer.local(row["send_at"]) - last_sched).total_seconds() - (time.time() - last_real)
            if wait > 0:
                alive(min(wait, 420))
                time.sleep(min(wait, 420))
        claim(lock, pace)
        started = time.time()
        try:
            m, uid, out = deliver(row)
        except Exception as e:
            row["status"], row["error"] = "failed", str(e)
            save(rows, lock)
            say(f"FAILED {tag}: {e}")
            continue
        row["status"] = "sending"
        save(rows, lock)
        try:
            mailer.smtp_send(row["account"], out, row["to"])
        except Exception as e:
            m.logout()
            row["status"], row["error"] = "failed", f"smtp: {e}"
            save(rows, lock)
            say(f"FAILED {tag}: smtp: {e}")
            continue
        row["status"], row["sent_at"] = "sent", datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        save(rows, lock)
        finish(row, m, uid)
        save(rows, lock, row, "sent")
        changed, last_real, last_sched = True, started, mailer.local(row["send_at"])
        say(f"SENT {tag} message {row['message_id']}" + (f" ({row['error']})" if row["error"] else ", draft deleted"))
    return changed


def run(dry=False, now=None):
    now = now or datetime.datetime.now().astimezone()
    rows = mailer.load_queue()
    cleaned = cleanup(rows, dry)
    if not dry:
        for r in retry_failed(rows):
            say(f"RETRY {r['kind']} {r['draft_id']} to {r['to']} ({r['company']}): {r['error']}")
            cleaned = True
        moved = reschedule(rows, now)
        for r, old in moved:
            say(f"RESCHEDULED {r['draft_id']} to {r['to']} ({r['company']}, {r['kind']}) from {old} to {r['send_at']}")
        if moved or cleaned:
            mailer.save_queue(rows)
            cleaned = True
    ctx = Context(rows, read_csv("recruiters.csv"), suppressed(), load_json("data/state.json", {}).get("halt", ""))
    pending = sorted((r for r in rows if r["status"] in ("pending", "sending")), key=lambda r: mailer.local(r["send_at"]))
    if not pending:
        say("nothing queued" + (" (dry run)" if dry else ""))
    lock, pace = threading.Lock(), [0.0]
    groups = [pending] if dry else [[r for r in pending if r["account"] == a] for a in sorted({r["account"] for r in pending})]
    with concurrent.futures.ThreadPoolExecutor(max(1, len(groups))) as ex:
        done = [f.result() for f in [ex.submit(send_rows, g, rows, ctx, dry, now, lock, pace) for g in groups]]
    changed = cleaned or any(done)
    if changed and not dry:
        alive()
        refresh_vault()


def main(argv):
    dry = "--dry-run" in argv
    os.makedirs(path("logs"), exist_ok=True)
    with open(path("data", "send_due.lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            say("another send_due.py is running")
            return
        alive()
        run(dry)


if __name__ == "__main__":
    main(sys.argv[1:])
