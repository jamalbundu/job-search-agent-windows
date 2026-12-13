import csv
import datetime
import email
import email.policy
import html
import imaplib
import os
import re
import smtplib
import subprocess
import time
import urllib.parse
from email.message import EmailMessage
from email.utils import formatdate, getaddresses, make_msgid, parseaddr

import me
from common import path

SERVICE = "recruiter-send"
REPLY_TO = me.APPS or me.OUTREACH
ACCOUNTS = me.ACCOUNTS
QUEUE = "data/send_queue.csv"
LABEL = "recruiter-agent"
COLS = ["draft_id", "account", "to", "subject", "send_at", "status", "force", "kind", "company", "gm_msgid", "queued_at", "sent_at",
        "message_id", "error"]
WRAPPED = re.compile(r"https?://(?:www\.)?google\.com/url\?[^\"'\s<>]+")


def load_queue():
    p = path(QUEUE)
    if not os.path.exists(p):
        return []
    with open(p, newline="", encoding="utf-8") as f:
        return [{k: r.get(k) or "" for k in COLS} for r in csv.DictReader(f)]


def save_queue(rows):
    p = path(QUEUE)
    tmp = p + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, p)


def password(account):
    import keyring
    value = keyring.get_password(SERVICE, account)
    if not value:
        raise RuntimeError(f"no stored password for service {SERVICE}, account {account}")
    return value


def connect(account):
    m = imaplib.IMAP4_SSL("imap.gmail.com", timeout=60)
    m.login(account, password(account))
    return m


def folder(m, flag):
    _, data = m.list()
    for line in data:
        s = line.decode() if isinstance(line, bytes) else str(line)
        hit = re.match(r'\((.*?)\) "(.*?)" (.*)$', s)
        if hit and flag in hit.group(1).split():
            name = hit.group(3).strip()
            return name if name.startswith('"') else '"' + name + '"'
    raise RuntimeError(f"no {flag} folder")


def select(m, flag, readonly=True):
    typ, _ = m.select(folder(m, flag), readonly=readonly)
    if typ != "OK":
        raise RuntimeError(f"cannot open {flag}")


def fetch(m, uid):
    _, data = m.uid("FETCH", uid, "(X-GM-MSGID BODY.PEEK[])")
    for part in data or []:
        if isinstance(part, tuple):
            gm = re.search(rb"X-GM-MSGID (\d+)", part[0])
            return (gm.group(1).decode() if gm else ""), email.message_from_bytes(part[1], policy=email.policy.default)
    return "", None


def search(m, *criteria):
    _, data = m.uid("SEARCH", None, *criteria)
    return [u.decode() for u in (data[0] or b"").split()] if data else []


def bare_subject(s):
    return re.sub(r"^((re|fwd?):\s*)+", "", (s or "").strip(), flags=re.I).strip().lower()


def recipients(msg):
    return [a.lower() for _, a in getaddresses(msg.get_all("To", []) + msg.get_all("Cc", []) + msg.get_all("Bcc", [])) if a]


def find_draft(m, to, subject, gm_msgid=""):
    select(m, "\\Drafts")
    if gm_msgid:
        for uid in search(m, "X-GM-MSGID", gm_msgid):
            gm, msg = fetch(m, uid)
            if msg is not None and gm == gm_msgid:
                return uid, gm, msg
    hits = []
    for uid in search(m, "TO", '"' + to + '"'):
        gm, msg = fetch(m, uid)
        if msg is not None and to.lower() in recipients(msg) and bare_subject(str(msg["Subject"])) == bare_subject(subject):
            hits.append((uid, gm, msg))
    if len(hits) > 1:
        raise RuntimeError(f"{len(hits)} drafts to {to} with that subject; refusing to guess")
    return hits[0] if hits else (None, "", None)


def problems(msg, account, to):
    out = []
    rcpt = recipients(msg)
    if rcpt != [to.lower()]:
        out.append(f"draft must be addressed to exactly one recipient ({to}); it has {rcpt or 'none'}")
    sender = parseaddr(str(msg["From"] or ""))[1].lower()
    if sender and sender != account:
        out.append(f"draft From is {sender}, not {account}")
    if any(p.get_content_disposition() == "attachment" for p in msg.walk()):
        out.append("draft has an attachment")
    if msg.get_body(("html",)) is None:
        out.append("draft has no HTML body")
    return out


def unwrap(text, is_html):
    def real(hit):
        raw = html.unescape(hit.group(0)) if is_html else hit.group(0)
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(raw).query).get("q")
        if not q:
            return hit.group(0)
        return html.escape(q[0], quote=True) if is_html else q[0]
    return WRAPPED.sub(real, text)


def build(msg, account):
    out = EmailMessage(policy=email.policy.SMTP)
    out["From"] = msg["From"] or account
    out["To"] = msg["To"]
    out["Subject"] = msg["Subject"]
    out["Reply-To"] = REPLY_TO
    for h in ("In-Reply-To", "References"):
        if msg[h]:
            out[h] = msg[h]
    out["Date"] = formatdate(localtime=True)
    out["Message-ID"] = make_msgid(domain="gmail.com")
    plain = msg.get_body(("plain",))
    page = msg.get_body(("html",))
    out.set_content(unwrap(plain.get_content(), False) if plain is not None else "")
    out.add_alternative(unwrap(page.get_content(), True), subtype="html")
    return out


def smtp_send(account, out, to):
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s:
        s.login(account, password(account))
        refused = s.send_message(out, from_addr=account, to_addrs=[to])
    if refused:
        raise RuntimeError(f"recipient refused: {refused}")


def in_sent(m, message_id, tries=6, wait=5):
    for i in range(tries):
        select(m, "\\Sent")
        if search(m, "HEADER", "Message-ID", '"' + message_id + '"'):
            return True
        if i + 1 < tries:
            time.sleep(wait)
    return False


def delete_draft(m, uid, gm_msgid):
    select(m, "\\Drafts", readonly=False)
    gm, msg = fetch(m, uid)
    if not gm or gm != gm_msgid:
        raise RuntimeError(f"draft uid {uid} is no longer message {gm_msgid}; not deleting")
    _, caps = m.capability()
    if "UIDPLUS" not in b" ".join(x for x in caps if isinstance(x, bytes)).decode().upper().split():
        raise RuntimeError("server has no UIDPLUS; refusing a folder-wide expunge")
    m.uid("STORE", uid, "+FLAGS", "(\\Deleted)")
    typ, _ = m.uid("EXPUNGE", uid)
    if typ != "OK":
        raise RuntimeError("expunge failed")


def label(m, flag, uids):
    if not uids:
        return 0
    select(m, flag, readonly=False)
    typ, _ = m.uid("STORE", ",".join(uids), "+X-GM-LABELS", "(" + LABEL + ")")
    if typ != "OK":
        raise RuntimeError(f"could not label {flag} uids {uids}")
    return len(uids)


def try_label(fn, *args):
    try:
        return fn(*args)
    except Exception as e:
        print(f"WARNING: {LABEL} label not applied: {e!r}")
        return 0


def label_drafts(items):
    n = 0
    for a in ACCOUNTS:
        m = connect(a)
        try:
            select(m, "\\Drafts")
            uids = set()
            for to, subject in items:
                for uid in search(m, "TO", '"' + to + '"'):
                    _, msg = fetch(m, uid)
                    if msg is not None and to.lower() in recipients(msg) and bare_subject(str(msg["Subject"])) == bare_subject(subject):
                        uids.add(uid)
            n += label(m, "\\Drafts", sorted(uids))
        finally:
            m.logout()
    return n


def label_sent(m, message_id):
    select(m, "\\Sent")
    return label(m, "\\Sent", search(m, "HEADER", "Message-ID", '"' + message_id + '"'))


def label_sent_since(account, to, subject, day):
    m = connect(account)
    try:
        select(m, "\\Sent")
        uids = [u for u in search(m, "TO", '"' + to + '"', "SINCE", day.strftime("%d-%b-%Y"))
                if bare_subject(str((fetch(m, u)[1] or {}).get("Subject", ""))) == bare_subject(subject)]
        return label(m, "\\Sent", uids)
    finally:
        m.logout()


def drafts(m):
    select(m, "\\Drafts")
    out = []
    for uid in search(m, "ALL"):
        _, data = m.uid("FETCH", uid, "(X-GM-MSGID X-GM-THRID BODY.PEEK[])")
        for part in data or []:
            if isinstance(part, tuple):
                gm, th = re.search(rb"X-GM-MSGID (\d+)", part[0]), re.search(rb"X-GM-THRID (\d+)", part[0])
                out.append({"uid": uid, "gm_msgid": gm.group(1).decode() if gm else "", "thrid": th.group(1).decode() if th else "",
                            "msg": email.message_from_bytes(part[1], policy=email.policy.default)})
                break
    return out


def thread_others(m, thrid, gm_msgid):
    select(m, "\\All")
    uids = search(m, "X-GM-THRID", thrid)
    if not uids:
        return 0
    _, data = m.uid("FETCH", ",".join(uids), "(X-GM-MSGID)")
    ids = [g.decode() for part in data or [] for g in re.findall(rb"X-GM-MSGID (\d+)", part[0] if isinstance(part, tuple) else part or b"")]
    return sum(g != gm_msgid for g in ids)


def sent_to(m, addr):
    select(m, "\\Sent")
    return bool(search(m, "TO", '"' + addr + '"'))


def sent_count(m, addr):
    select(m, "\\Sent")
    return len(search(m, "TO", '"' + addr + '"'))


def thread_problem(m, msg, to):
    irt = (msg["In-Reply-To"] or "").strip()
    if not irt:
        return "follow-up draft has no In-Reply-To header"
    if irt not in (msg["References"] or ""):
        return "follow-up draft's References header does not include the original message"
    select(m, "\\Sent")
    uids = search(m, "HEADER", "Message-ID", '"' + irt + '"')
    if not uids:
        return "the original message is not in this account's Sent folder"
    _, orig = fetch(m, uids[0])
    if orig is None or to.lower() not in recipients(orig):
        return "the original message was not sent to this recipient"
    if bare_subject(str(orig["Subject"])) != bare_subject(str(msg["Subject"])):
        return "follow-up subject differs from the original thread"
    return ""


def heard_from(m, addr, since=None):
    select(m, "\\All")
    crit = ["FROM", '"' + addr + '"'] + (["SINCE", since.strftime("%d-%b-%Y")] if since else [])
    return bool(search(m, *crit))


def local(s):
    t = datetime.datetime.fromisoformat(s)
    return t.astimezone() if t.tzinfo is None else t
