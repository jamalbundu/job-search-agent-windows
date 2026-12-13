import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mailer
import me
from common import next_send_day, read_csv, send_allowed

USAGE = "usage: python scripts/send_queue.py <draft_id> <ISO local time, e.g. 2030-01-15T09:00> [--force]"


def resolve(draft_id):
    for c in read_csv("recruiters.csv"):
        if draft_id and draft_id == c.get("reply_draft_id"):
            raise SystemExit(f"{draft_id} is a reply draft; only outreach and follow-up drafts can be queued")
        kind = "first" if draft_id == c.get("draft_id") and c["status"] == "drafted" else (
            "followup" if draft_id == c.get("followup_draft_id") and c["status"] == "followup_drafted" else "")
        if kind:
            return c, kind
    raise SystemExit(f"{draft_id} is not a waiting outreach or follow-up draft in recruiters.csv")


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 2:
        raise SystemExit(USAGE)
    draft_id, when = args
    try:
        send_at = mailer.local(when)
    except ValueError:
        raise SystemExit(USAGE)
    now = datetime.datetime.now().astimezone()
    if send_at < now - datetime.timedelta(hours=2):
        raise SystemExit(f"{send_at.isoformat()} is more than 2 hours in the past")
    if "--force" not in argv and not send_allowed(send_at.date()):
        moved = datetime.datetime.combine(next_send_day(send_at.date()), send_at.timetz())
        print(f"{send_at:%a %Y-%m-%d} is a weekend or no-send day (data/no_send_days.json); rolled to {moved:%a %Y-%m-%d %H:%M}")
        send_at = moved
    c, kind = resolve(draft_id)
    account = c.get("draft_account") or me.OUTREACH
    to = c["email"].strip().lower()
    rows = mailer.load_queue()
    for r in rows:
        if r["status"] in ("pending", "sending", "sent") and (r["draft_id"] == draft_id or (r["to"] == to and r["kind"] == kind)):
            raise SystemExit(f"already queued or sent: {r['draft_id']} to {r['to']} ({r['status']}, {r['send_at']})")
    m = mailer.connect(account)
    try:
        uid, gm, msg = mailer.find_draft(m, to, c.get("draft_subject", ""))
    finally:
        m.logout()
    if msg is None:
        raise SystemExit(f"no draft to {to} with subject {c.get('draft_subject', '')!r} in {account} Drafts")
    bad = mailer.problems(msg, account, to)
    if bad:
        raise SystemExit("refused: " + "; ".join(bad))
    rows.append({"draft_id": draft_id, "account": account, "to": to, "subject": str(msg["Subject"]), "send_at": send_at.isoformat(timespec="minutes"),
                 "status": "pending", "force": "true" if "--force" in argv else "false", "kind": kind, "company": c["company"],
                 "gm_msgid": gm, "queued_at": now.isoformat(timespec="seconds"), "sent_at": "", "message_id": "", "error": ""})
    mailer.save_queue(rows)
    print(f"Queued {kind} draft {draft_id} to {to} ({c['company']}) from {account} at {send_at:%a %Y-%m-%d %H:%M}"
          + (" (force: weekends and no-send days allowed)" if "--force" in argv else ""))


if __name__ == "__main__":
    main(sys.argv[1:])
