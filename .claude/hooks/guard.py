import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    CFG = json.load(open(os.path.join(ROOT, "settings.json"), encoding="utf-8"))
except (OSError, ValueError):
    CFG = {}
APPS = str(CFG.get("apps_email") or "").strip().lower()
OUTREACH = str(CFG.get("outreach_email") or "").strip().lower()
G1 = "mcp__claude_ai_Gmail__"
G2 = "mcp__claude_ai_Gmail_" + str(CFG.get("outreach_connector") or "").strip() + "__"
SEND_EXCEPTION = ("the only automatic sends are rows in data/send_queue.csv, queued by the owner with scripts/send_queue.py or, when auto_queue is true in settings.json, by the agent with "
                  "scripts/queue_all.py (first emails and eligible day-7 follow-ups), sent by the Task Scheduler job JobSearchAgentSend (scripts/send_due.py), "
                  "never on weekends or the dates in data/no_send_days.json unless the owner passed --force personally")
READ_ONLY_OK = ("search_threads", "get_thread", "get_message", "list_drafts", "get_draft", "list_labels", "download_gmail_attachment")


def block(msg):
    print(f"BLOCKED by the job-search-agent guard: {msg}", file=sys.stderr)
    sys.exit(2)


ev = json.load(sys.stdin)
name = ev.get("tool_name", "")
inp = ev.get("tool_input", {}) or {}


def data_file(*parts):
    return os.path.join(ROOT, "data", *parts)


def inbox1_outreach_ok(inp):
    try:
        pending = json.load(open(data_file("drafts_pending.json")))
    except (OSError, ValueError):
        return False
    to = [t.strip().lower() for t in inp.get("to", [])]
    if len(to) != 1 or inp.get("cc"):
        return False
    return any(p.get("to", "").lower() == to[0] and p.get("account") == APPS and p.get("kind") in ("first", "supersede")
               and p.get("subject") == inp.get("subject") for p in pending)


def digest_sent_today():
    import datetime
    try:
        st = json.load(open(data_file("state.json")))
    except (OSError, ValueError):
        return False
    return str(st.get("last_digest_sent_at", ""))[:10] == datetime.date.today().isoformat()


if name.startswith("mcp__claude_ai_Gmail") and not (name.startswith(G1) or name.startswith(G2)):
    if not name.endswith(READ_ONLY_OK):
        block("this Gmail connector is not one of the two accounts in settings.json; it is read-only here")

if name in (G1 + "create_draft", G1 + "update_draft"):
    if os.environ.get("RECRUITER_UNATTENDED") == "1" and os.environ.get("RECRUITER_PHASE") != "draft":
        block("applications-account drafts are created only in the draft phase")
    if inp.get("attachments") or inp.get("bcc"):
        block("applications-account drafts carry no attachments and no bcc")
    if name.endswith("create_draft") and not inp.get("replyToMessageId") and not str(inp.get("subject", "")).lower().startswith("re:") and not inbox1_outreach_ok(inp):
        block("the applications account allows reply drafts and the outreach drafts listed in data/drafts_pending.json for that account")
    if name.endswith("update_draft"):
        import csv
        try:
            known = {r.get("reply_draft_id") for r in csv.DictReader(open(os.path.join(ROOT, "recruiters.csv")))}
        except OSError:
            known = set()
        if not inp.get("draftId") or inp["draftId"] not in known:
            block("applications-account update_draft is allowed only on reply drafts recorded in recruiters.csv")
elif name.startswith(G1) and not name.endswith(READ_ONLY_OK):
    block("the applications account is read-only except reply drafts and the outreach drafts listed in data/drafts_pending.json (never send, reply, forward, delete, trash, label or change settings)")

if name.startswith("mcp__claude_ai_Gmail") and name.endswith("send_message"):
    to = [t.strip().lower() for t in inp.get("to", [])]
    if name != G2 + "send_message" or not APPS or inp.get("draftId") or to != [APPS] or inp.get("cc") or inp.get("bcc") or not str(inp.get("subject", "")).startswith("Job digest"):
        block("Claude never sends: the digest from the outreach account to the applications account is its only send, and " + SEND_EXCEPTION)
    if digest_sent_today() and not os.path.exists(data_file("digest_test")):
        block("the digest was already sent today; exactly one digest a day")

if name in (G2 + "create_draft", G2 + "update_draft"):
    if os.path.exists(data_file("draft_test")) and ([t.strip().lower() for t in inp.get("to", [])] != [APPS] or inp.get("cc") or inp.get("bcc")):
        block("draft test mode: drafts may only be addressed to the applications account")

NEVER_REMOVE = ("delete_draft", "trash_message", "trash_thread", "untrash_message", "untrash_thread", "label_message", "label_thread",
                "unlabel_message", "unlabel_thread", "update_message_labels", "mark_message_spam", "mark_thread_spam",
                "unmark_message_spam", "unmark_thread_spam", "apply_sensitive_message_label", "apply_sensitive_thread_label",
                "delete_label", "create_label", "update_label")
if name.startswith("mcp__claude_ai_Gmail") and name.endswith(NEVER_REMOVE):
    block("never delete, trash or move any email or draft, in either account; only create new drafts")

if name.startswith("mcp__claude_ai_Gmail") and name.endswith(("__forward", "__reply")):
    block("forward/reply would send mail; only drafts are made")

if name == "Bash":
    import re
    cmd = str(inp.get("command", ""))
    if re.search(r"python\S*\s[^|;&\n]*send_queue\.py|import\s+send_queue|from\s+send_queue\s", cmd):
        block("scripts/send_queue.py is the owner's; Claude queues only with scripts/queue_all.py; " + SEND_EXCEPTION)
    for run in re.findall(r"python\S*\s[^|;&\n]*send_due\.py[^|;&\n]*|import\s+send_due|from\s+send_due\s", cmd):
        if "--dry-run" not in run:
            block("Claude may run scripts/send_due.py only with --dry-run; " + SEND_EXCEPTION)
    if re.search(r"smtplib|smtp\.gmail\.com|imaplib|imap\.gmail\.com|import\s+mailer|from\s+mailer\s", cmd):
        block("Claude never opens SMTP or IMAP itself; " + SEND_EXCEPTION)
    if re.search(r"find-generic-password|dump-keychain|add-generic-password|delete-generic-password|keyring|cmdkey|CredRead", cmd, re.I) or (
            "recruiter-send" in cmd and re.search(r"launchctl\s+(load|bootstrap|kickstart|enable)|schtasks|ScheduledTask", cmd, re.I)):
        block("stored passwords and the send job are the owner's to read, store and load")
if name in ("Edit", "Write", "NotebookEdit", "MultiEdit") and "send_queue.csv" in str(inp.get("file_path", "")):
    block("data/send_queue.csv is written only by scripts/send_queue.py (the owner), scripts/queue_all.py and scripts/send_due.py")
if name in ("Edit", "Write", "NotebookEdit", "MultiEdit") and os.path.basename(str(inp.get("file_path", ""))) in ("settings.json", ".env"):
    if os.environ.get("RECRUITER_UNATTENDED") == "1":
        block("unattended runs never change settings.json or .env")

SCREEN = ("mcp__claude-in-chrome__", "mcp__playwright__", "mcp__chrome-devtools__", "mcp__computer-use__")
BAD_PAGES = r"mail\.google\.|gmail\.com|outlook\.(live|office)|myaccount\.google|accounts\.google|/settings|billing|checkout|payment|/login|sign-?in|password"
SEND_KEYS = r"cmd\+(return|enter)|ctrl\+(return|enter)|cmd\+shift\+d|\b(mail|outlook|messages|slack|system settings|system preferences|keychain|1password|wallet)\b"
FORM_TOOLS = ("fill_form", "form_input", "file_upload", "upload_file", "browser_file_upload", "browser_fill_form")

if name == "WebFetch" or "navigate" in name or name.startswith(SCREEN + ("mcp__firecrawl__", "mcp__perplexity__")):
    if "linkedin.com" in json.dumps(inp).lower():
        block("never browse or automate LinkedIn")

if name.startswith(SCREEN):
    import re
    text = json.dumps(inp).lower()
    url = str(inp.get("url") or inp.get("uri") or "")
    if re.search(BAD_PAGES, url.lower()):
        block("browser and screen tools never open mail, account, login, password, settings or payment pages")
    if name.endswith(FORM_TOOLS):
        block("browser and screen tools never fill whole forms or upload files")
    if re.search(r"\b(?:\d[ -]?){13,19}\b", text) or re.search(r"passw|cvv|cvc|card.?number|security.?code", text):
        block("never enter passwords or payment details through a browser or the screen")
    if name.startswith("mcp__computer-use__") and re.search(SEND_KEYS, text):
        block("never send, reply, forward or change settings through the screen")
    if os.environ.get("RECRUITER_UNATTENDED") == "1" and url and not re.match(r"^(https?://([a-z0-9-]+\.)*apollo\.io(/|$|#)|about:blank|chrome://newtab)", url.lower()):
        block("unattended browser runs only open app.apollo.io")

sys.exit(0)
