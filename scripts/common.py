import settings
import me
import csv
import datetime
import json
import os
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

ROLE_COLS = ["company", "title", "location", "url", "sources", "posted_date", "pay_range", "tier", "status", "first_seen", "closed_date", "digest_date", "pay_low", "pay_high", "pay_basis", "pay_confidence", "pay_est",
             "last_checked", "closed_hits", "closed_reason", "missing_since"]
CONTACT_COLS = ["name", "email", "company", "title", "tier", "mode", "role_title", "role_url", "hook", "hook_source",
                "source", "status", "last_contacted", "draft_id", "contact_type", "sent_date", "followup_draft_id",
                "draft_subject", "location", "seniority", "departments", "thread_id", "alumni", "alumni_source",
                "reply_date", "reply_summary", "reply_sentiment", "reply_draft_id", "reply_handled", "followup_date", "sent_message_id", "outreach_tier", "drafted_at",
                "affil_org", "affil_confidence", "affil_source_url", "affil_checked_date", "affil_chapter",
                "draft_account", "priority_group", "superseded_draft_id", "sent_from"]
SUPPRESSION_COLS = ["email", "name", "company", "reason", "date_added"]
APP_COLS = ["company", "role", "date_applied", "status", "confidence", "source_email", "message_id", "account",
            "matched_role_url", "confirmed", "starred", "job_number", "email_ids"]
ACTIVE_APP_STATUSES = {"applied", "assessment", "interview"}
PAUSE_STATUSES = {"assessment", "interview"}
INTERVIEW_OUTREACH_OK = set()
USER_ROLE_STATUSES = {"applied", "skipped"}

ALIASES = {str(k).lower(): str(v) for k, v in (settings.get("company_aliases") or {}).items()}


def path(*parts):
    return os.path.join(ROOT, *parts)


def load_env():
    f = path(".env")
    if os.path.exists(f):
        for line in open(f):
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.strip().split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def today():
    return datetime.date.today()


_CSV_CACHE = {}


def read_csv(name):
    f = path(name)
    if not os.path.exists(f):
        return []
    key = (f, os.stat(f).st_mtime_ns)
    if key not in _CSV_CACHE:
        with open(f, newline="", encoding="utf-8") as fh:
            _CSV_CACHE[key] = list(csv.DictReader(fh))
    return [dict(r) for r in _CSV_CACHE[key]]


def write_csv(name, cols, rows):
    f = path(name)
    tmp = f + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})
    os.replace(tmp, f)


def load_json(name, default):
    f = path(name)
    if not os.path.exists(f):
        return default
    with open(f, encoding="utf-8") as fh:
        return json.load(fh)


def save_json(name, obj):
    f = path(name)
    tmp = f + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2)
    os.replace(tmp, f)


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def norm_url(u):
    p = urlsplit((u or "").strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith("utm_") and k.lower() not in ("ref", "src", "source", "gh_src")]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), urlencode(q), ""))


_TARGETS = {}


def targets():
    f = path("target_companies.txt")
    if not os.path.exists(f):
        return []
    key = os.stat(f).st_mtime_ns
    if key not in _TARGETS:
        _TARGETS[key] = [l.strip() for l in open(f) if l.strip() and not l.startswith("#")]
    return list(_TARGETS[key])


def alias_name(company):
    n = norm(company)
    for alias, t in ALIASES.items():
        if n == alias or n.startswith(alias + " "):
            return t
    return None


def tier1_name(company):
    n = norm(company)
    a = norm(alias_name(company) or "")
    for t in targets():
        tn = norm(t)
        if n == tn or n.startswith(tn + " ") or (a and (a == tn or a.startswith(tn + " "))):
            return t
    return None


def canon(company):
    return tier1_name(company) or alias_name(company)


def tier(company):
    return "1" if tier1_name(company) else "2"


def hiring_unit(company, role):
    return company


def same_company(a, b):
    ta, tb = canon(a), canon(b)
    if ta or tb:
        return ta == tb
    return norm(a) == norm(b)


def suppressed():
    rows = read_csv("suppression.csv")
    return {r["email"].strip().lower() for r in rows if r.get("email")}, {norm(r["company"]) for r in rows if r.get("company") and not r.get("email")}


APOLLO_DAILY_CREDITS = settings.get("apollo_daily_credits")
APOLLO_LOW_BALANCE = max(20, 2 * settings.get("apollo_daily_credits"))
FIRECRAWL_VERIFY_DAILY = 15


def apollo_limit(day=None):
    day = day or today()
    if day.weekday() < 5:
        return APOLLO_DAILY_CREDITS
    return sum(COMPANY_OVERRIDES[n].get("apollo_first_day", 0) for n in weekend_overrides(day))


DAILY_CEILING = settings.get("daily_email_ceiling")
COMPANY_DAY_CAP = settings.get("company_day_cap")
BOUNCE_HALT = 0.03
BOUNCE_WINDOW = 100
SEND_START = settings.get("send_start")
SEND_END = settings.get("send_end")
INBOX1 = me.APPS


def apollo_low(s):
    try:
        b = float(s.get("apollo_balance"))
    except (TypeError, ValueError):
        return ""
    return f"Apollo balance is {b:,.0f} credits, under {APOLLO_LOW_BALANCE}: top up Apollo or contact search will stall." if b < APOLLO_LOW_BALANCE else ""


def quota_entries(day=None, data=None):
    data = load_json("data/daily_quotas.json", {}) if data is None else data
    return data.get((day or today()).isoformat(), {})


def day_quotas(day=None, data=None):
    return {k: v["n"] if isinstance(v, dict) else v for k, v in quota_entries(day, data).items()}


def day_extras(day=None, data=None):
    return {k: v["n"] for k, v in quota_entries(day, data).items() if isinstance(v, dict) and v.get("extra")}


def extra_company(company, day=None, data=None):
    return quota_name(company, day_extras(day, data))


def quota_name(company, quotas):
    return next((q for q in quotas if same_company(company, q)), None)


def hard_to_reach():
    f = path("data", "hard_to_reach.txt")
    return [l.strip() for l in open(f) if l.strip()] if os.path.exists(f) else []


def hard_company(company):
    c = norm(company).replace(" ", "")
    return any(same_company(company, h) or c.startswith(norm(h).replace(" ", "")) for h in hard_to_reach())


def active_overrides(day=None):
    d = (day or today()).isoformat()
    return {n: o for n, o in COMPANY_OVERRIDES.items() if o["start"] <= d <= o["until"]}


def weekend_overrides(day=None):
    day = day or today()
    return [n for n, o in active_overrides(day).items() if o.get("weekend_start") and o["start"] == day.isoformat()]


def daily_ceiling(day=None):
    return max([DAILY_CEILING] + [o.get("daily_ceiling", 0) for o in active_overrides(day).values()]) + sum(day_extras(day).values())


def override_day_limit(o, day=None):
    return o.get("first_day", o["per_day"]) if (day or today()).isoformat() == o["start"] else o["per_day"]


def inbox1_cap(o, day=None):
    return (o.get("inbox1_by_date") or {}).get((day or today()).isoformat(), o.get("inbox1_per_day", 0))


def override_apollo_limit(o, day=None):
    return o.get("apollo_first_day", o.get("apollo", 0)) if (day or today()).isoformat() == o["start"] else o.get("apollo", 0)


def override_spend(s, company, kind, add=0, day=None):
    d = (day or today()).isoformat()
    spend = s["override_spend"] = {k: v for k, v in s.get("override_spend", {}).items() if k[:7] == d[:7]}
    cur = spend.setdefault(d, {}).setdefault(company, {"apollo": 0, "firecrawl": 0})
    cur[kind] += add
    return cur[kind]

FIRECRAWL_MONTHLY_BUDGET = settings.get("firecrawl_monthly_credits")
FIRECRAWL_ALERT_SHARE = 0.8
MAIN_ORG = me.MAIN_ORG
ALUMNI_ORG = (me.SCHOOL_SHORT + " alumni") if me.SCHOOL_SHORT else ""
MAIN_ORGS = {MAIN_ORG: me.org_rx([MAIN_ORG])} if MAIN_ORG else {}
EXTRA_ORGS = me.AFFILIATIONS[1:]
OTHER_ORGS = {o: me.org_rx([o]) for o in EXTRA_ORGS}
if ALUMNI_ORG:
    OTHER_ORGS[ALUMNI_ORG] = me.SCHOOL_RX
USER_ORGS = {o: "a member of " + o for o in me.AFFILIATIONS}
AFFIL_RECHECK_DAYS = 90
AFFIL_MAX_CANDIDATES = 40
AFFIL_MAX_CALLS = 3
AFFIL_LOW_BUDGET_SHARE = 0.15
AFFIL_SIGNALS = ("company", "school", "city", "role")
VAULT = me.VAULT


def apollo_spent_today(s):
    d = s.get("apollo_spend", {})
    return d.get("credits", 0) if d.get("date") == today().isoformat() else 0


def state():
    return load_json("data/state.json", {})


def save_state(s):
    save_json("data/state.json", s)


def _compact(s):
    return re.sub(r"[^a-z]", "", (s or "").lower())


def pause_exempt(company):
    c = _compact(company)
    for e in load_json("data/pause_exemptions.json", {}).get("companies", []):
        if c and any(_compact(n) and (c == _compact(n) or c.startswith(_compact(n))) for n in [e["name"]] + e.get("aliases", [])):
            return e
    return None


def contact_banned(company, email):
    dom = (email or "").split("@")[-1].lower()
    for e in me.PAST_EMPLOYERS:
        b, c = norm(e), me.compact(e)
        if b and (norm(company) == b or norm(company).startswith(b + " ")):
            return True
        if c and re.search(r"(^|\.)" + re.escape(c) + r"\.", dom):
            return True
    return False


def interviewing(company, apps):
    if (tier1_name(company) or company) in INTERVIEW_OUTREACH_OK or pause_exempt(company):
        return False
    return any(same_company(a["company"], company) and a["status"] in PAUSE_STATUSES and a["confirmed"] == "yes" for a in apps)


def rejected(company, apps):
    return any(same_company(a["company"], company) and a["status"] == "rejected" for a in apps)


def company_suppressed(company, sup_companies):
    n = norm(company)
    return any(n == s or n.startswith(s + " ") for s in sup_companies)


def excluded_company(company, apps):
    _, sup_companies = suppressed()
    return company_suppressed(company, sup_companies) or interviewing(company, apps)


_ACTIVE = {}


def active_applications():
    key = tuple(os.stat(path(f)).st_mtime_ns if os.path.exists(path(f)) else 0 for f in ("applications.csv", "suppression.csv"))
    if key not in _ACTIVE:
        apps = read_csv("applications.csv")
        _ACTIVE[key] = [a for a in apps if a["confirmed"] == "yes" and a["status"] in ACTIVE_APP_STATUSES
                        and not excluded_company(a["company"], apps)]
    return [dict(a) for a in _ACTIVE[key]]


def application_for(company):
    apps = [a for a in active_applications() if same_company(a["company"], company)]
    apps.sort(key=lambda a: (a.get("starred") == "yes", bool(re.search(settings.get("titles_include"), a["role"], re.I)) or not a["role"],
                             a["date_applied"]), reverse=True)
    return apps[0] if apps else None


COMPANY_OVERRIDES = {}


def override_name(company):
    return next((n for n in COMPANY_OVERRIDES if same_company(company, n)), None)


def override_for(company, day=None):
    n = override_name(company)
    d = (day or today()).isoformat()
    return COMPANY_OVERRIDES[n] if n and COMPANY_OVERRIDES[n]["start"] <= d <= COMPANY_OVERRIDES[n]["until"] else None


def override_lines(day=None):
    d = (day or today()).isoformat()
    return [f"{n}: starred exception {o['start']} to {o['until']} (ends automatically after {o['until']}), {o['per_day']} new "
            f"draft{'s' if o['per_day'] > 1 else ''} per weekday" + (f" ({o['first_day']} on {o['start']})" if o.get("first_day") else "")
            + f", {o['total']} total this cycle" + (f", daily draft ceiling {o['daily_ceiling']}" if o.get("daily_ceiling") else "")
            + (f", Apollo up to {o['apollo']} credits a weekday ({o.get('apollo_first_day', o['apollo'])} on {o['start']})" if o.get("apollo") else "")
            + (f", up to {o['inbox1_per_day']} drafts a day in {INBOX1}" if o.get("inbox1_per_day") else "")
            + f", drafts for review; targeting {o['targeting']}"
            for n, o in COMPANY_OVERRIDES.items() if o["start"] <= d <= o["until"]]


def starred_company(company, day=None):
    if override_name(company):
        return override_for(company, day) is not None
    return any(same_company(a["company"], company) and a.get("starred") == "yes" for a in active_applications())


def no_send_days():
    return set(load_json("data/no_send_days.json", {}).get("dates", []))


def send_allowed(day):
    return day.weekday() < 5 and day.isoformat() not in no_send_days()


def next_send_day(day):
    day += datetime.timedelta(days=1)
    while not send_allowed(day):
        day += datetime.timedelta(days=1)
    return day


def caps_lifted(day):
    return load_json("data/cap_override.json", {}).get("date") == day.isoformat()


UNVALIDATED = ("apollo needs validation", "apollo unverified", "apollo guessed")
