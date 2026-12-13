import datetime
import difflib
import html
import math
import os
import re

import me
import settings
from common import (ALUMNI_ORG, UNVALIDATED, day_extras, day_quotas, extra_company, quota_name, COMPANY_DAY_CAP, DAILY_CEILING, FIRECRAWL_VERIFY_DAILY, hard_company, hard_to_reach, contact_banned, interviewing, apollo_limit, active_overrides, inbox1_cap, daily_ceiling, INBOX1, override_apollo_limit, override_day_limit, override_name, override_spend, weekend_overrides, CONTACT_COLS, MAIN_ORGS, USER_ORGS, MAIN_ORG, override_for, apollo_spent_today, company_suppressed, starred_company, active_applications, application_for, excluded_company, load_json, norm, path, read_csv, same_company, save_json, save_state, state,
                    pause_exempt, suppressed, targets, tier, tier1_name, today, write_csv)

MAX_PER_COMPANY = 8
CONTACT_TARGET = 2 * DAILY_CEILING
PASS_SIZE = 3
SPREAD_MIN = 20
MAX_PER_COMPANY_PER_DAY = 2
BASE_CAP = 10
DAILY_MAX = 15
CAP_STEP = 5
TIER2_TOTAL = 2
TIER3_TOTAL = 2
RECENT_DAYS = 7
STALE_APP_DAYS = 14
TIER4_TRIAL = 50
TYPE_ORDER = {"alumni": 0, "recruiter": 1, "team": 2}
GUESSED = ("guessed", "extrapolated")
STARRED_SLOTS = 3
STARRED_WAVE_GAP_DAYS = 2
REACHED = ("drafted", "sent", "followup_drafted", "followup_sent", "replied", "bounced")


def archive(rel):
    f = path(rel)
    if os.path.exists(f):
        os.replace(f, f.replace(".json", f".{datetime.datetime.now():%Y%m%d%H%M%S}.done.json"))


def wanted_location(loc):
    from jobs import wanted_location as wl
    return wl(loc)


def contacts_by_company(rows):
    out = {}
    for r in rows:
        out.setdefault(tier1_name(r["company"]) or norm(r["company"]), []).append(r)
    return out


def best_role(company, roles):
    rs = [r for r in roles if same_company(r["company"], company) and r["status"] != "skipped" and (r["status"] == "applied" or wanted_location(r["location"]))]
    rs.sort(key=lambda r: r["posted_date"] or "", reverse=True)
    rs.sort(key=lambda r: (r["status"] != "applied", r["status"] != "new"))
    return rs[0] if rs else None


def recently_contacted(c, days=30):
    d = c.get("last_contacted")
    return bool(d) and (today() - datetime.date.fromisoformat(d)).days < days


def ingest_apollo():
    data = load_json("data/apollo_results.json", None)
    if data is None:
        return 0
    s = state()
    if "balance" in data:
        s["apollo_balance"] = data["balance"]
        s["apollo_balance_date"] = today().isoformat()
    spent = apollo_spent_today(s) + int(data.get("credits_spent", 0))
    s["apollo_spend"] = {"date": today().isoformat(), "credits": spent}
    for co, n in (data.get("override_credits") or {}).items():
        o = override_for(co)
        if o:
            used = override_spend(s, override_name(co), "apollo", int(n))
            if used > override_apollo_limit(o):
                print(f"ALERT: {override_name(co)} Apollo spend today is {used}, over its limit of {override_apollo_limit(o)}. Stop and tell the owner.")
    save_state(s)
    s["firecrawl_verify"] = {"date": today().isoformat(), "n": firecrawl_verified_today(s) + int(data.get("firecrawl_verified", 0))}
    save_state(s)
    if spent > apollo_limit():
        print(f"ALERT: Apollo spend today is {spent} credits, over the runaway guard of {apollo_limit()} (0 on weekends). Stop and tell the owner.")
    rows = read_csv("recruiters.csv")
    roles = read_csv("roles.csv")
    sup_emails, sup_companies = suppressed()
    have = {r["email"].lower() for r in rows}
    per_company = {k: len(v) for k, v in contacts_by_company(rows).items()}
    people = sorted(data.get("people", []), key=lambda p: TYPE_ORDER.get(p.get("contact_type"), 9))
    added, skipped = 0, {}
    for p in people:
        email = (p.get("email") or "").strip().lower()
        ck = tier1_name(p["company"]) or norm(p["company"])
        reason = None
        old = next((r for r in rows if r["email"].lower() == email), None)
        if old and p.get("email_status") == "valid" and old.get("source") in UNVALIDATED:
            old["source"] = "apollo"
            reason = "validated a found contact"
        elif p.get("email_status") != "valid":
            reason = "email not validated (only Apollo validation result valid is kept)"
        elif p.get("country") and p["country"] not in ("United States", "US", "USA"):
            reason = "not US-based"
        elif email in sup_emails or company_suppressed(p["company"], sup_companies):
            reason = "suppressed"
        elif email in have:
            reason = "already in recruiters.csv"
        if reason:
            skipped[reason] = skipped.get(reason, 0) + 1
            continue
        app = application_for(p["company"])
        role = best_role(p["company"], roles)
        if app:
            mode, role_title, role_url = "applied", app["role"], app["matched_role_url"]
        elif p["contact_type"] != "recruiter" and role and tier(p["company"]) == "1" and role["status"] in ("new", "open"):
            mode, role_title, role_url = "referral", role["title"], role["url"]
        elif p["contact_type"] == "recruiter" and role:
            mode, role_title, role_url = "role", role["title"], role["url"]
        else:
            mode, role_title, role_url = "general", "", ""
        rows.append({
            "name": p["name"], "email": email, "company": p["company"], "title": p.get("title", ""),
            "tier": tier(p["company"]), "mode": mode, "role_title": role_title, "role_url": role_url,
            "hook": p.get("hook", "") if p.get("hook_source") else "", "hook_source": p.get("hook_source", ""),
            "source": "apollo", "status": "found", "contact_type": p["contact_type"],
            "location": p.get("location", ""), "seniority": p.get("seniority", ""), "departments": p.get("departments", ""),
            "alumni": "yes" if p.get("alumni_source") else "", "alumni_source": p.get("alumni_source", ""),
            "priority_group": str(p.get("priority_group", "")) if override_for(p["company"]) else "",
        })
        have.add(email)
        per_company[ck] = per_company.get(ck, 0) + 1
        added += 1
    write_csv("recruiters.csv", CONTACT_COLS, rows)
    archive("data/apollo_results.json")
    s = state()
    d = today().isoformat()
    s["contacts_found"] = {d: (s.get("contacts_found") or {}).get(d, 0) + added}
    if data.get("exhausted"):
        s["contacts_exhausted"] = {d: True}
    save_state(s)
    print(f"Apollo ingest: added {added} contacts; skipped {skipped or 'none'}")
    return added


def firecrawl_verified_today(s):
    v = s.get("firecrawl_verify") or {}
    return v.get("n", 0) if v.get("date") == today().isoformat() else 0


def contact_requests(limit):
    roles = read_csv("roles.csv")
    have = contacts_by_company(read_csv("recruiters.csv"))
    _, sup_companies = suppressed()
    apps = read_csv("applications.csv")
    try:
        import vault
        held = vault.no_outreach_names()
    except Exception:
        held = []
    catch_all = [c for c in load_json("data/catch_all_companies.json", {}).get("companies", []) if not extra_company(c)]
    companies = {}
    for r in roles:
        if r["status"] == "applied" or (r["status"] == "new" and wanted_location(r["location"])):
            companies.setdefault(tier1_name(r["company"]) or r["company"], r)
    for t in hard_to_reach() + targets():
        companies.setdefault(t, None)
    for a in active_applications():
        companies.setdefault(tier1_name(a["company"]) or a["company"], None)
    reqs = []
    for name, role in companies.items():
        k = tier1_name(name) or norm(name)
        o = override_for(name)
        need = override_need(name, o) if o and o.get("order") == "priority" else MAX_PER_COMPANY
        if need <= 0 or norm(name) in sup_companies or excluded_company(name, apps) or any(same_company(name, h) for h in held + catch_all):
            continue
        r = best_role(name, roles)
        app = application_for(name)
        reqs.append({"company": name, "tier": tier(name), "needed": need, **({"targeting": o["targeting"], "override_until": o["until"]} if o else {}),
                     "role_title": app["role"] if app else (r["title"] if r else ""),
                     "role_status": "applied" if app else (r["status"] if r else ""),
                     "applied_date": app["date_applied"] if app else "",
                     "searched": bool(have.get(k)),
                     "open_roles": sum(same_company(x["company"], name) and x["status"] in ("new", "open") for x in roles)})
    key = company_order(roles)
    reqs.sort(key=lambda q: key(tier1_name(q["company"]) or norm(q["company"]), q["company"]))
    s = state()
    ready = len(pick_pool(eligible_contacts(s)))
    target = max(0, CONTACT_TARGET - s.get("drafts_by_day", {}).get(today().isoformat(), 0) - ready)
    quotas = day_quotas()
    rows, eligible = read_csv("recruiters.csv"), pick_pool(eligible_contacts(s))
    out, total = [], 0
    for qn, want in quotas.items():
        have_n = sum(bool(quota_name(c["company"], [qn])) for c in eligible)
        done = sum(bool(quota_name(r["company"], [qn])) and (r.get("drafted_at") or "")[:10] == today().isoformat() for r in rows)
        base = next((q for q in reqs if same_company(q["company"], qn)), None)
        if base:
            reqs.remove(base)
        elif norm(qn) in sup_companies or excluded_company(qn, apps) or any(same_company(qn, h) for h in held + catch_all):
            print(f"QUOTA {qn}: not searchable today (suppressed, paused, held or catch-all); the normal pool fills its {want}")
            continue
        else:
            app, r = application_for(qn), best_role(qn, roles)
            base = {"company": qn, "tier": tier(qn), "role_title": app["role"] if app else (r["title"] if r else ""),
                    "role_status": "applied" if app else (r["status"] if r else ""), "applied_date": app["date_applied"] if app else "",
                    "searched": bool(have.get(tier1_name(qn) or norm(qn))), "open_roles": sum(same_company(x["company"], qn) and x["status"] in ("new", "open") for x in roles)}
        need = max(0, want - have_n - done)
        out.append(dict(base, needed=need, quota=want, targeting=f"today's quota: early-career recruiting, {me.ROLE_TITLE}s and team leads, {me.LEVEL} {me.ROLE_FAMILY} people, alumni, "
                        "spread across teams and offices" + ("; recruiters and hiring contacts first" if base.get("role_status") == "applied" else "")
                        + ("; on top of the daily ceiling; catch-all domain bypassed today only, but every email still needs Apollo validation valid; "
                           "never anyone already emailed from either account or who replied" if extra_company(qn) else "")))
        total += need
    for q in reqs[:limit]:
        if total >= target:
            break
        q["needed"] = min(q["needed"], target - total)
        total += q["needed"]
        out.append(q)
    return out


def contacts(limit):
    if not settings.get("outreach_enabled"):
        print("Outreach is off (outreach_enabled is false in settings.json). Nothing was searched or drafted.")
        return []
    ingest_apollo()
    reqs = contact_requests(limit)
    save_json("data/contact_requests.json", reqs)
    est = sum(q["needed"] for q in reqs)
    s = state()
    print(f"\nContact requests for this run: {len(reqs)} companies -> data/contact_requests.json")
    for q in reqs:
        print(f"  {'QUOTA ' + str(q['quota']) if q.get('quota') else 'tier ' + q['tier']}  {q['company']:28} need {q['needed']}  open roles {q['open_roles']}  top: {q['role_title'] or '-'}")
    left = max(0, apollo_limit() - apollo_spent_today(s))
    todo = [{"name": c["name"], "email": c["email"], "company": c["company"]} for c in read_csv("recruiters.csv") if c["status"] in ("found", "drafted") and c.get("source") in UNVALIDATED]
    save_json("data/validation_requests.json", todo)
    print(f"Estimated Apollo cost: about {2 * est} credits (1 reveal plus 1 Apollo email validation per contact; validation is mandatory even when the search says verified; people search is free)")
    print(f"Only email_status \"valid\" from Apollo email validation is kept. {len(todo)} found contacts wait for validation in data/validation_requests.json: "
          "validate each and put the valid ones in data/apollo_results.json people with email_status \"valid\" (1 credit each).")
    print(f"Apollo spent today {apollo_spent_today(s)}; runaway guard {apollo_limit()} ({left} left). Search until {DAILY_CEILING} first-email drafts exist; found contacts are reused first.")
    print(f"Firecrawl email verification for unverified emails: {firecrawl_verified_today(s)} of {FIRECRAWL_VERIFY_DAILY} used today; skip catch-all companies; "
          "put the count in data/apollo_results.json \"firecrawl_verified\": N.")
    for n, o in active_overrides().items():
        if o.get("apollo"):
            used = override_spend(s, n, "apollo")
            print(f"{n} exception: up to {override_apollo_limit(o)} Apollo credits today for {n} ({used} used, {max(0, override_apollo_limit(o) - used)} left); "
                  f"put {n}'s share in data/apollo_results.json \"override_credits\": {{\"{n}\": N}}.")
    save_state(s)
    print(f"Last known Apollo balance: {s.get('apollo_balance', 'unknown')}")


def override_need(name, o):
    rows = read_csv("recruiters.csv")
    day = today().isoformat()
    done = sum(same_company(r["company"], name) and (r.get("drafted_at") or "")[:10] == day for r in rows)
    ready = sum(same_company(r["company"], name) and r["status"] == "found" and priority_group(r) is not None for r in rows)
    return max(0, override_day_limit(o) - done - ready)


def first_name(c):
    return c["name"].split()[0] if c["name"] else "there"


def company_notes(c):
    notes = load_json("data/company_notes.json", {})
    return notes.get(tier1_name(c["company"]) or c["company"]) or notes.get(c["company"])


def profile_field(label):
    for line in open(path("profile.md"), encoding="utf-8"):
        m = re.match(rf"\s*-\s*{label}:\s*(\S+)", line)
        if m:
            return m.group(1)
    return ""


SIGNATURE_LINES = [x for x in (me.NAME, me.TITLE_LINE) if x] + ([""] + [x for x in (me.SCHOOL.upper(), me.DEGREE_LINE) if x] if me.SCHOOL or me.DEGREE_LINE else [])
CONTACT_LINES = [(label, value) for label, value in
                 (("Email", me.APPS), ("Phone", me.PHONE), ("LinkedIn", me.LINKEDIN)) if value]
SIGNATURE = "\n".join(SIGNATURE_LINES + [f"{label}: {value}" for label, value in CONTACT_LINES])
SANS = "font-family:Arial,Helvetica,sans-serif;font-size:13px;line-height:1.45"


def contact_value_html(label, value):
    v = html.escape(value)
    if label == "LinkedIn":
        return f'<a href="https://www.{v}" style="color:#0a58ca;text-decoration:underline">{v}</a>'
    return v


SIGNATURE_HTML = (
    f'<div style="margin-top:18px;padding-top:10px;max-width:480px;border-top:2px solid {me.BRAND_COLOR}">'
    '<div style="font-family:Georgia,\'Times New Roman\',serif;font-size:20px;font-weight:bold;'
    f'line-height:1.3;color:#1a1a2e">{html.escape(me.NAME)}</div>'
    + (f'<div style="{SANS};color:#333333">{html.escape(me.TITLE_LINE)}</div>' if me.TITLE_LINE else "")
    + (f'<div style="{SANS};font-weight:bold;color:{me.BRAND_COLOR};text-transform:uppercase;padding-top:13px">{html.escape(me.SCHOOL)}</div>' if me.SCHOOL else "")
    + (f'<div style="{SANS};color:#333333">{html.escape(me.DEGREE_LINE)}</div>' if me.DEGREE_LINE else "")
    + "".join(f'<div style="{SANS};color:#333333">{label}: {contact_value_html(label, value)}</div>'
              for label, value in CONTACT_LINES)
    + "</div>"
)
def fmt_date(d):
    dt = datetime.date.fromisoformat(d)
    return f"{dt:%B} {dt.day}"


def poss(name):
    return name + ("'" if name.endswith("s") else "'s")


def with_signature(body):
    return f"{body}\n{SIGNATURE}"


def html_with_signature(body):
    text = html.escape(body).replace("\n", "<br>")
    return f'<div dir="ltr">{text}</div>{SIGNATURE_HTML}'


def nums(text):
    return {n.rstrip(".,") for n in re.findall(r"\d[\d,.]*", text or "")}


PROFILE_NUMS = nums(open(path("profile.md"), encoding="utf-8").read()) if os.path.exists(path("profile.md")) else set()


def shingles(text, n=8):
    w = re.findall(r"[a-z0-9']+", text.lower())
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


def log_quality(email, problems, final):
    os.makedirs(path("logs"), exist_ok=True)
    with open(path("logs", "quality.log"), "a", encoding="utf-8") as fh:
        fh.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M} {'REJECTED' if final else 'rewrote'} {email}: {'; '.join(problems)}\n")


def is_weekend():
    return today().weekday() >= 5


def exception_only():
    return weekend_overrides() if is_weekend() else []


def daily_cap(s):
    if s.get("halt"):
        return 0, f"HALTED: {s['halt']}. Fix the cause, then run python run.py clear-halt."
    if not s.get("approved_date"):
        made = s.get("dry_run_drafts", 0)
        return max(0, 5 - made), "dry run (5 drafts total until you approve with: python run.py approve)"
    return daily_ceiling(), f"{daily_ceiling()} new first emails a day (follow-ups on top, no cap)"


STAGE_RANK = {"applied": 0, "assessment": 1, "interview": 2}
ROLE_FAMILIES = [tuple(x) for x in settings.get("focus_areas")]
SKIP_TITLES = settings.get("contact_skip_titles")
KIND_RANK = {"recruiter": 0, "team": 1, "manager": 2}


def stage(company):
    ranks = [STAGE_RANK[a["status"]] for a in active_applications() if same_company(a["company"], company)]
    return max(ranks) if ranks else 0


def latest_applied(company):
    app = application_for(company)
    return app["date_applied"] if app else ""


def company_priority(company):
    d = latest_applied(company)
    if not d:
        return 0
    days = datetime.date.fromisoformat(d).toordinal()
    return days + (7 if stage(company) == STAGE_RANK["assessment"] else 0) + (100000 if starred_company(company) else 0)


def company_key(c):
    return tier1_name(c["company"]) or norm(c["company"])


def contact_kind(c):
    if c["contact_type"] == "recruiter":
        return "recruiter"
    title = re.sub(re.escape(settings.get("role_title")), "", c.get("title", ""), flags=re.I)
    if re.search(r"manager|director|head of|\blead\b", title, re.I):
        return "manager"
    return "team"


def role_locations(app):
    if not app or not app.get("matched_role_url"):
        return ""
    return next((r["location"] for r in read_csv("roles.csv") if r["url"] == app["matched_role_url"]), "")


def contact_rank(c):
    app = application_for(c["company"])
    role = (app or {}).get("role") or c.get("role_title", "")
    kind = contact_kind(c)
    score, why = KIND_RANK[kind] * 10, []
    text = f"{c.get('title', '')} {c.get('departments', '')}".lower()
    if kind == "recruiter":
        if re.search(r"university|campus|early career|new grad|emerging talent|graduate", text):
            score -= 3
            why.append("recruits early-career hires")
    else:
        fams = [(n, pat) for n, rp, pat in ROLE_FAMILIES if re.search(rp, role.lower())]
        hit = next((n for n, pat in fams if re.search(pat, text)), None)
        if hit:
            score -= 3
            why.append(f"works in {hit}, matching the role")
        elif not fams and re.search(settings.get("team_titles"), text):
            score -= 1
            why.append("works in the same field as the role")
    state = (c.get("location") or "").split(",")[-1].strip()
    locs = role_locations(app)
    if state and locs and re.search(rf"\b{re.escape(state)}\b", locs):
        score -= 2
        why.append(f"based in {c['location']}, one of the role's locations")
    if kind == "team" and (c.get("seniority") == "entry" or c["contact_type"] == "alumni"):
        score -= 2
        why.append("early-career, likely to reply and refer")
    if re.search(EXEC_TITLES, c.get("title", ""), re.I):
        score += 8
        why.append("executive, deprioritized")
    if c.get("seniority") == "head":
        score += 2
        why.append("senior talent lead")
    return score, kind, why


def explain(c):
    score, kind, why = contact_rank(c)
    app = application_for(c["company"])
    role = (app or {}).get("role") or me.ROLE_FAMILY + " role"
    where = ", ".join(x for x in (c.get("departments"), c.get("location")) if x)
    return f"{KIND_LABEL[kind]}: {c.get('title', '')} ({where}) for {role}" + (f"; {'; '.join(why)}" if why else "")


KIND_LABEL = {"recruiter": "Recruiter", "team": "Team member", "manager": "Manager"}
TIER_NAMES = {1: "Tier 1 starred applications", 2: "Tier 2 recent applications", 3: "Tier 3 referral-first", 4: "Tier 4 general"}
OUT_STATUSES = REACHED + ("talking",)


def kind_of(c):
    return "alumni" if c.get("alumni") == "yes" else contact_kind(c)


def wave_of(c):
    return 1 if c.get("alumni") == "yes" or c["contact_type"] == "recruiter" else 2


def classify(c):
    if c["mode"] == "applied":
        if starred_company(c["company"]):
            return 1
        app = application_for(c["company"])
        if (app and app["date_applied"] and (today() - datetime.date.fromisoformat(app["date_applied"])).days > STALE_APP_DAYS
                and any(r["status"] in ("followup_drafted", "followup_sent") for r in company_out(read_csv("recruiters.csv"), company_key(c)))):
            return 4
        return 2
    return 3 if c["mode"] == "referral" else 4


def tier_of(c):
    return int(c["outreach_tier"]) if c.get("outreach_tier") else classify(c)


def company_out(rows, k):
    return [r for r in rows if company_key(r) == k and r["status"] in OUT_STATUSES]


def recent_out_companies(rows, days=RECENT_DAYS):
    cut = (today() - datetime.timedelta(days=days)).isoformat()
    keys = {company_key(r) for r in rows if r["status"] in OUT_STATUSES and r.get("last_contacted", "") >= cut}
    keys |= {company_key({"company": v["company"]}) for v in load_json("data/conversations.json", {}).values()
             if v.get("company") and v.get("last_from") == "me" and v.get("last_date", "")[:10] >= cut}
    return keys


GROUP_ORDER = ("recruiter", "alumni", "team", "manager")
GROUP_WHY = {"recruiter": "recruits for the role and can move the application forward",
             "manager": "manages a team you could join and can speak to how it hires and grows new people",
             "alumni": "fellow alum who can refer or give a real read on the team",
             "team": "joined in a similar role recently and can give an honest view of the interview and the team"}


def target_group(c):
    if c["contact_type"] == "recruiter":
        return "recruiter"
    if contact_kind(c) == "manager" or re.search(r"\blead\b", c.get("title", ""), re.I):
        return "manager"
    return "alumni" if c.get("alumni") == "yes" else "team"


EXEC_TITLES = r"\b(vp|vice president|chief|cto|ceo|cfo|coo|cio|head of|svp|evp|president|founder|co-founder|general counsel)\b"
ENG_TITLES = settings.get("team_titles")
EARLY_RECRUITER = r"universit|campus|early[- ]?career|new[- ]?grad|emerging talent|\bintern|student|graduate|program"
PRIORITY_GROUPS = {1: "verified main affiliation", 2: "other listed affiliation or fellow alum", 3: "early-career recruiter", 4: "posting team",
                   5: "recent hire at the same level", 6: "team member or manager on a hiring team", 7: "credible US team member"}
PRIORITY_ORDER = (3, 5, 1, 2, 4, 6, 7)


def priority_group(c):
    if affil_rank(c) == 0:
        return 1
    if affil_rank(c) == 1 or c.get("alumni") == "yes":
        return 2
    title = c.get("title", "")
    if c["contact_type"] == "recruiter":
        return 3 if re.search(EARLY_RECRUITER, title, re.I) else None
    if not re.search(ENG_TITLES, title, re.I) or re.search(EXEC_TITLES, title, re.I):
        return None
    g = str(c.get("priority_group", "")).strip()
    return int(g) if g in ("4", "5", "6", "7") else 7


INBOX1_ORDER = {1: "recruiter", 2: "posting team", 3: "verified main affiliation", 4: "other verified affiliation",
                5: "alum who manages a team", 6: "other alum"}


def inbox1_rank(c):
    if priority_group(c) is None:
        return None
    if c["contact_type"] == "recruiter":
        return 1
    if priority_group(c) == 4:
        return 2
    if affil_rank(c) in (0, 1):
        return 3 + affil_rank(c)
    if c.get("alumni") == "yes":
        return 5 if contact_kind(c) == "manager" else 6
    return None


def inbox1_drafts_allowed():
    import settings
    return bool(settings.get("split_first_emails"))


def assign_accounts(pending, contacts, used, day=None, split=None):
    split = inbox1_drafts_allowed() if split is None else split
    n = dict(used)
    for p in pending:
        c = contacts.get(p["to"].lower(), {})
        if p.get("kind") == "followup":
            p["account"] = c.get("draft_account") or c.get("sent_from") or me.OUTREACH
        elif p.get("kind") == "first" and split:
            p["account"] = INBOX1 if n.get(INBOX1, 0) < n.get(me.OUTREACH, 0) else me.OUTREACH
            n[p["account"]] = n.get(p["account"], 0) + 1
        else:
            p["account"] = p.get("account") or me.OUTREACH
    return pending


def override_due(cands, reached, used_n, o, day=None):
    day = day or today()
    limit = override_day_limit(o, day)
    room = min(limit - max(used_n, sum(r.get("last_contacted") == day.isoformat() for r in reached)), o["total"] - len(reached))
    if room <= 0:
        return []
    done = {r["email"].lower() for r in reached}
    if o.get("order") == "priority":
        cands = [c for c in cands if c["email"].lower() not in done and priority_group(c) is not None]
        return sorted(cands, key=lambda c: (PRIORITY_ORDER.index(priority_group(c)), send_class(c), contact_rank(c)[0]))[:room]
    counts = {g: sum(target_group(r) == g for r in reached) for g in GROUP_ORDER}
    cands = [c for c in cands if c["email"].lower() not in done]
    return sorted(cands, key=lambda c: (counts[target_group(c)], GROUP_ORDER.index(target_group(c)), contact_rank(c)[0]))[:min(room, 1)]


def starred_due(cands, reached, used_n):
    o = override_for(cands[0]["company"]) if cands else None
    if o:
        return override_due(cands, reached, used_n, o)
    room = min(MAX_PER_COMPANY_PER_DAY - used_n, STARRED_SLOTS - len(reached))
    if room <= 0:
        return []
    day = today()
    ranked = sorted(cands, key=recruiter_first)
    dates = sorted(datetime.date.fromisoformat(r["last_contacted"]) for r in reached if r.get("last_contacted"))
    first = dates[0] if dates else None
    pick = []
    if not any(r["contact_type"] == "recruiter" and r.get("alumni") != "yes" for r in reached):
        pick += [c for c in ranked if c["contact_type"] == "recruiter" and c.get("alumni") != "yes"][:1]
    if not any(r.get("alumni") == "yes" for r in reached):
        pick += [c for c in ranked if c.get("alumni") == "yes"][:1]
    if first is None or first == day:
        if not pick and not reached:
            pick = ranked[:1]
        return pick[:room]
    if (day - dates[-1]).days < STARRED_WAVE_GAP_DAYS:
        return []
    if pick:
        return pick[:1]
    if not any(wave_of(r) == 2 for r in reached):
        return [c for c in ranked if wave_of(c) == 2][:1]
    return []


def by_company(pool):
    groups = {}
    for c in sorted(pool, key=lambda c: -company_priority(c["company"])):
        groups.setdefault(company_key(c), []).append(c)
    return groups


def pick_tier1(pool, n, rows, used):
    pick = []
    groups = by_company(pool)
    for k, g in sorted(groups.items(), key=lambda kv: (override_for(kv[1][0]["company"]) or {}).get("per_day", 0)):
        reached = [r for r in company_out(rows, k) if r["status"] in REACHED]
        pick += starred_due(g, reached, used.get(k, 0))[:n - len(pick)]
    return pick


def pick_per_company(pool, n, rows, used, total_max, skip_recent, contact_key, company_key_fn=None):
    recent = recent_out_companies(rows) if skip_recent else set()
    groups = by_company(pool)
    order = sorted(groups, key=company_key_fn) if company_key_fn else list(groups)
    pick = []
    for k in order:
        if len(pick) >= n:
            break
        if used.get(k, 0) >= 1 or k in recent or len(company_out(rows, k)) >= total_max:
            continue
        pick.append(sorted(groups[k], key=contact_key)[0])
    return pick


NEW_GRAD_TITLE = r"\b(i|1|new grad|associate|junior|entry)\b"


def send_class(c):
    kind = contact_kind(c)
    if kind == "recruiter":
        return 0 if re.search(EARLY_RECRUITER, f"{c.get('title', '')} {c.get('departments', '')}", re.I) else 1
    if kind == "team":
        return 2 if c.get("seniority") == "entry" or c.get("alumni") == "yes" or re.search(NEW_GRAD_TITLE, c.get("title", ""), re.I) else 3
    return 4


def recruiter_first(c):
    return (send_class(c), affil_rank(c), c.get("alumni") != "yes", contact_rank(c)[0])


def affil_rank(c):
    if c.get("affil_confidence") != "verified" or not c.get("affil_org"):
        return 3
    return 0 if c["affil_org"] == MAIN_ORG else 1 if c["affil_org"] in MAIN_ORGS else 2


def pick_affinity(pool, n, rows, used):
    recent, pick, taken = recent_out_companies(rows), [], set()
    has_recruiter = {company_key(c) for c in pool if c["contact_type"] == "recruiter"}
    for c in sorted((c for c in pool if affil_rank(c) < 2 and not override_for(c["company"]) and company_key(c) not in has_recruiter),
                    key=lambda c: (affil_rank(c), contact_rank(c)[0])):
        k, starred = company_key(c), classify(c) == 1
        if len(pick) >= n:
            break
        if k in taken or used.get(k, 0) >= 1 or (k in recent and not starred) or len(company_out(rows, k)) >= (STARRED_SLOTS if starred else TIER2_TOTAL):
            continue
        pick.append(c)
        taken.add(k)
    return pick


def tier4_open(rows):
    sent = [r for r in rows if r.get("sent_date") and tier_of(r) == 4]
    return not (len(sent) >= TIER4_TRIAL and sum(bool(r.get("reply_date")) for r in sent) <= 1)


MIX_ORDER = {"recruiter": 0, "team": 1, "manager": 2}


def company_order(roles=None):
    roles = read_csv("roles.csv") if roles is None else roles
    applied = {company_key({"company": a["company"]}): company_priority(a["company"]) for a in active_applications()}
    wanted = {tier1_name(t) or norm(t) for t in targets()}
    open_roles = {}
    for r in roles:
        if r.get("status") in ("new", "open", "seen"):
            open_roles.setdefault(company_key(r), []).append(r)

    hard = [tier1_name(h) or norm(h) for h in hard_to_reach()]

    def key(k, company):
        pay = max((int(r.get("pay_high") or 0) for r in open_roles.get(k, [])), default=0)
        if k in applied and starred_company(company):
            return (1, -applied[k], 0)
        if hard_company(company):
            return (2, hard.index(k) if k in hard else len(hard), 0)
        if k in wanted:
            return (3, -pay, 0)
        if k in applied:
            return (4, -applied[k], 0)
        if k in open_roles:
            return (5, -pay, 0)
        return (6, tier(company), 0)
    return key


def mix_rank(group, rows):
    reached = [r for r in rows if company_key(r) == company_key(group[0]) and r["status"] in OUT_STATUSES]
    done = {k: sum(contact_kind(r) == k for r in reached) for k in MIX_ORDER}
    seen = {k: 0 for k in MIX_ORDER}
    out = []
    for c in sorted(group, key=recruiter_first):
        k = contact_kind(c)
        out.append(((done[k] + seen[k], MIX_ORDER[k]), c))
        seen[k] += 1
    return [c for _, c in sorted(out, key=lambda x: x[0])]


def pick_tiers(pool, t1_room, base_room, rows, used, fups_fn, day=None, quotas=None, extras=None):
    pool = pick_pool(pool)
    n = max(0, min(t1_room, base_room))
    key = company_order()
    quotas = day_quotas(day) if quotas is None else quotas
    groups, quota_groups = {}, {q: [] for q in quotas}
    for c in pool:
        q = quota_name(c["company"], quotas)
        (quota_groups[q] if q else groups.setdefault(company_key(c), [])).append(c)
    extras = day_extras(day) if extras is None else extras
    left_x = {q: max(0, quotas[q] - sum(v for k, v in used.items() if quota_name(k, [q]))) for q in extras if q in quotas}
    picks = [c for q in left_x for c in sorted(mix_rank(quota_groups[q], rows), key=lambda c: c.get("source") == "apollo guessed")[:left_x[q]]]
    n = max(0, n - sum(left_x.values())) + len(picks)
    for q, g in quota_groups.items():
        done = sum(v for k, v in used.items() if quota_name(k, [q]))
        picks += mix_rank(g, rows)[:max(0, min(quotas[q] - done, n - len(picks)))] if g and q not in left_x else []
    order = sorted(groups, key=lambda k: (key(k, groups[k][0]["company"]), min(affil_rank(c) for c in groups[k])))
    left = {k: mix_rank(groups[k], rows) for k in order}
    took = {k: used.get(k, 0) for k in order}

    def take(k):
        cap = PASS_SIZE if hard_company(groups[k][0]["company"]) else min(PASS_SIZE, COMPANY_DAY_CAP - took[k])
        got = left[k][:max(0, min(cap, n - len(picks)))]
        left[k], took[k] = left[k][len(got):], took[k] + len(got)
        picks.extend(got)
        return len(got)
    spread = 0
    for k in order:
        if spread >= SPREAD_MIN:
            break
        spread += take(k) > 0
    for t in sorted({key(k, groups[k][0]["company"])[0] for k in order}):
        tier_keys = [k for k in order if key(k, groups[k][0]["company"])[0] == t]
        while len(picks) < n and sum(take(k) for k in tier_keys):
            pass
    fups = fups_fn(len(rows) + 1)
    return [c for c in picks if classify(c) == 1], [c for c in picks if classify(c) != 1], fups


def quota_report(quotas, picks, used, extras=()):
    out = {}
    for q, want in quotas.items():
        done = sum(v for k, v in used.items() if quota_name(k, [q])) + sum(bool(quota_name(c["company"], [q])) for c in picks)
        if done < want:
            out[q] = {"quota": want, "picked": done, "why": f"only {done} eligible contacts found after searching; "
                      + (f"on top of the daily ceiling, so the other {want - done} stay unfilled" if q in extras else f"the normal pool filled the other {want - done}")}
    return out


def skeleton(c, body):
    for v in (c["name"], first_name(c), c["company"], c.get("role_title", "")):
        if v:
            body = body.replace(v, "")
    return body


def too_similar(c, body, kept):
    s = skeleton(c, body)
    return any(difflib.SequenceMatcher(None, s, k).ratio() > 0.8 for k in kept)


def ingest_draft_results():
    res = load_json("data/draft_results.json", None)
    if res is None:
        return
    rows = read_csv("recruiters.csv")
    by_email = {r["email"].lower(): r for r in rows}
    s = state()
    day = today().isoformat()
    for d in res:
        c = by_email.get(d["email"].lower())
        if not c:
            print(f"WARNING: draft result for unknown contact {d['email']}")
            continue
        if d.get("kind") == "supersede":
            if c["status"] != "drafted" or c.get("superseded_draft_id") or c.get("draft_account") == INBOX1:
                print(f"WARNING: supersede result for {c['email']} ignored (status {c['status']}, already superseded or already in {INBOX1})")
                continue
            c["superseded_draft_id"], c["draft_id"], c["draft_account"] = c["draft_id"], d["draft_id"], INBOX1
            arc = archive_bodies()
            if c["email"].lower() in arc:
                arc[c["email"].lower()]["draft_id"] = d["draft_id"]
                save_json("data/draft_archive.json", arc)
            continue
        src = next((p for p in load_json("data/drafts_pending.json", []) if p["to"].lower() == c["email"].lower()), None)
        if src and src.get("kind") != "followup":
            c["draft_account"] = src.get("account", me.OUTREACH)
            c["hook_source"] = src.get("hook_source", "")
            arc = archive_bodies()
            arc[c["email"].lower()] = {"company_key": company_key(c), "core": src["core"], "draft_id": d["draft_id"],
                                       "hook_source": src.get("hook_source", ""), "active": True}
            save_json("data/draft_archive.json", arc)
        c["drafted_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        if d.get("kind") == "followup":
            c["followup_draft_id"], c["status"], c["followup_date"] = d["draft_id"], "followup_drafted", day
        elif d.get("kind") == "rewrite":
            c["draft_subject"] = d.get("subject", c.get("draft_subject", ""))
        else:
            c["draft_id"], c["status"], c["last_contacted"] = d["draft_id"], "drafted", day
            c["draft_subject"] = d.get("subject", "")
            if override_for(c["company"]):
                import vault
                vault.log_override_contact(c, target_group(c), GROUP_WHY[target_group(c)])
            src_tier = next((p.get("outreach_tier") for p in load_json("data/drafts_pending.json", []) if p["to"].lower() == c["email"].lower()), "")
            c["outreach_tier"] = str(src_tier or classify(c))
            save_json("data/queue.json", [q for q in load_json("data/queue.json", []) if q["to"].lower() != c["email"].lower()])
            s["drafts_by_day"] = {**s.get("drafts_by_day", {}), day: s.get("drafts_by_day", {}).get(day, 0) + 1}
            if not s.get("approved_date"):
                s["dry_run_drafts"] = s.get("dry_run_drafts", 0) + 1
    write_csv("recruiters.csv", CONTACT_COLS, rows)
    save_state(s)
    import mailer
    tags = [(d["email"], d.get("subject") or by_email[d["email"].lower()].get("draft_subject", "")) for d in res if d["email"].lower() in by_email]
    print(f"Labeled {mailer.try_label(mailer.label_drafts, tags)} draft(s) {mailer.LABEL}")
    archive("data/draft_results.json")
    archive("data/drafts_written.json")
    archive("data/draft_briefs.json")
    print(f"Recorded {len(res)} Gmail drafts in recruiters.csv")
    import vault
    vault.refresh_graph(contacts=True)


def archive_bodies():
    return load_json("data/draft_archive.json", {})


def sentences(text):
    parts = re.split(r"(?<=[.?!])\s+|\n+", text)
    return {re.sub(r"\s+", " ", p).strip().lower() for p in parts if len(p.split()) > 3}


VOICE_HYPE = r"would love to|passionate|dream (company|job|role)|!!|synerg|rockstar|ninja|thrilled|game.?changer"
EMOJI = r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]"
ALUMNI_CLAIM = r"fellow alum|also an alum|also went to (" + me.SCHOOL_RX + r")|\balum(nus|na|ni)?\b"
ASK = r"would you|could you|if you (ever )?have|open to|grateful (for|to hear)|pointer|point me|happy to chat|a short chat|a quick chat"
REDIRECT = r"right person|wrong person|point me (to|toward|towards|in the (right )?direction)|direct me|connect me with|someone (else )?(who|better|on)|better person|better placed|pass (this|me|my note) (on|along)|forward (this|my note)"
SIGNOFF = r"^[A-Za-z ,'-]{2,30},$"


def starred_note(c):
    notes = {norm(k): v for k, v in load_json("data/starred_notes.json", {}).items()}
    return notes.get(norm(tier1_name(c["company"]) or c["company"])) or notes.get(norm(c["company"])) or {}


def brief(c, kind="first"):
    app = application_for(c["company"]) if c["mode"] == "applied" else None
    role = (app or {}).get("role") or c.get("role_title", "")
    n, sn = company_notes(c) or {}, starred_note(c) if classify(c) == 1 else {}
    facts = [{"fact": x, "source": n["source"]} for x in n.get("curious", [])] + [{"fact": d["line"], "source": d["source"]} for d in sn.get("details", [])]
    import vault
    facts += [f for f in vault.research_facts(c["company"]) if f["source"] not in {x["source"] for x in facts}]
    co = company_key(c)
    others = [v for e, v in archive_bodies().items() if v["company_key"] == co and e != c["email"].lower()]
    b = {"email": c["email"], "kind": kind, "name": c["name"], "first_name": first_name(c), "title": c.get("title", ""),
         "company": c["company"], "contact_type": c["contact_type"], "contact_kind": kind_of(c),
         "alumni_confirmed": c.get("alumni") == "yes", "alumni_source": c.get("alumni_source", ""),
         "mode": c["mode"], "tier": classify(c), "role": role, "role_named": bool(role),
         "applied_date": (app or {}).get("date_applied", ""), "applied_when": fmt_date(app["date_applied"]) if app and app["date_applied"] else "",
         "why_this_person": explain(c), "facts": facts, "resume_tie_ideas": tie_ideas(c, n.get("tie", []) + sn.get("ties", [])),
         "used_at_company": [{"core": v["core"], "source": v.get("hook_source", "")} for v in others],
         "draft_id": c.get("draft_id", "") if kind == "rewrite" else ""}
    b["affiliation"] = affiliation_brief(c)
    o = override_for(c["company"])
    if o and o.get("order") == "priority":
        b["priority_group"] = f"{priority_group(c)}: {PRIORITY_GROUPS.get(priority_group(c), '')}"
        b["must_say"] = o["required_text"] + "; " + o["forbidden_text"]
        b["tailor"] = "tailor the email to this person's team or area at this company when it is known from their title or a saved fact"
    if o and o.get("approved_facts"):
        b["must_mention"] = o["required_text"]
        b["approved_facts"] = o["approved_facts"]
        b["details_used_at_company"] = sorted({d for v in others for d, pat in o["details"].items() if re.search(pat, v["core"], re.I)})
    if kind == "followup":
        b.update({"subject": "Re: " + c["draft_subject"], "reply_to_message_id": c["sent_message_id"], "thread_id": c["thread_id"],
                  "previous_email": archive_bodies().get(c["email"].lower(), {}).get("core", ""), "sent_date": c.get("sent_date", "")[:10]})
    return b


def employer_lines():
    return []


def tie_ideas(c, ideas):
    banned = (pause_exempt(c["company"]) or {}).get("never_mention", [])
    out = ideas + [f"Resume experience you may mention (numbers exactly as written): {l}" for l in employer_lines()]
    return [t for t in out if not any(re.search(r"\s*".join(map(re.escape, b.split())), t, re.I) for b in banned)]


def affiliation_brief(c):
    rank, org, chapter = affil_rank(c), c.get("affil_org", ""), c.get("affil_chapter", "")
    if rank == 3 or org not in me.AFFILIATIONS:
        return None
    where = f" ({chapter})" if chapter else ""
    how = (f"One natural sentence early in the email noting the shared connection through {org}{where}, "
           "then the normal ask. Mention only an organization you actually belong to.")
    return {"org": org, "their_chapter": chapter, "me": USER_ORGS.get(org, ""), "how": how,
            "never": "Never say how you know (no profile, no research, no 'I looked you up'); say only that you noticed the connection. One sentence, then the normal ask."}


def opener(body):
    paras = [x for x in body.strip().split("\n\n") if x.strip()]
    first = paras[0].split("\n", 1)[0]
    rest = first.split(",", 1)[1].strip() if "," in first and len(first.split(",", 1)[1].strip()) > 10 else (paras[1] if len(paras) > 1 else "")
    return re.split(r"(?<=[.?!])\s", rest.strip())[0].lower()


def signoff(body):
    return [x for x in body.strip().split("\n") if x.strip()][-1].strip()


def voice_problems(b, subject, body, source):
    p, followup = [], b["kind"] == "followup"
    lines = [x for x in body.strip().split("\n") if x.strip()]
    if not lines or not re.match(rf"(hi|hello|hey|dear|good (morning|afternoon))\s+{re.escape(b['first_name'])}\b", lines[0], re.I):
        p.append(f"open by greeting {b['first_name']} by first name")
    words = len(body.split())
    if words < (25 if followup else 50) or words > (120 if followup else 190):
        p.append(f"{words} words: keep it readable in under a minute ({'25-120' if followup else '50-190'} words)")
    if not re.match(SIGNOFF, signoff(body)):
        p.append("end with a short sign-off line like 'Best,' (the signature is added after it)")
    if re.search(r"https?://|www\.|\.com\b|\.io\b|\.org\b", body):
        p.append("contains a link")
    for phrase in (pause_exempt(b["company"]) or {}).get("never_mention", []):
        if re.search(r"\s*".join(map(re.escape, phrase.split())), subject + " " + body, re.I):
            p.append(f"never mention {phrase.title()} to {b['company']}")
    if re.search(r"\$\s?\d|~\s?\$|\[(posted|est\.)\]|\(est\.\)|\bsalary\b|\bpay range\b|\bcompensation\b", body, re.I):
        p.append("mentions pay")
    if re.search(EMOJI, body + subject):
        p.append("no emojis")
    if re.search(VOICE_HYPE, body, re.I):
        p.append("hype or stiff phrasing")
    if body.count("?") > 2:
        p.append("too many questions: keep to one gentle ask")
    elif "?" not in body and not re.search(ASK, body, re.I):
        p.append("include a gentle ask (a short chat, a referral or a pointer) that is easy to decline")
    if not re.search(REDIRECT, body, re.I):
        p.append("add a respectful redirect line: if you are not the right person, could you point me toward someone who is")
    p += affiliation_problems(b, body)
    if not b.get("affiliation") and re.search(ORG_WORDS, subject, re.I):
        p.append("subject mentions an organization without a verified match")
    if re.search(ALUMNI_CLAIM, re.sub(r"alumni chapter", "", body, flags=re.I), re.I) and not b["alumni_confirmed"]:
        p.append("mentions an alumni match that is not confirmed")
    if not followup:
        if me.SCHOOL and not re.search(me.SCHOOL_RX + r"|\balum", body, re.I):
            p.append("say who you are: " + (me.INTRO or me.SCHOOL_SHORT))
        if b["mode"] == "applied":
            if not re.search(r"\bapplied\b|\bapplication\b", body, re.I):
                p.append("say that you applied")
            if b["role_named"] and b["role"].lower() not in body.lower():
                p.append(f"name the role exactly: {b['role']}")
            if not b["role_named"] and (me.ROLE_FAMILY + " role").lower() not in body.lower():
                p.append(f"role is not named in the confirmation: say 'a {me.ROLE_FAMILY} role', never invent a title")
        elif re.search(r"\bapplied\b|\bapplication\b|put in an", body, re.I):
            p.append("must not say or imply that you applied (you have not)")
        if source and source not in {f["source"] for f in b["facts"]}:
            p.append("source must be one of the brief's saved, verified sources (or empty for general team curiosity)")
        if not source and b["facts"] and b["tier"] == 1:
            p.append("starred drafts use one of the saved, verified facts")
    elif b.get("subject") and subject != b["subject"]:
        p.append(f"follow-up keeps the thread subject: {b['subject']}")
    o = override_for(b["company"])
    if o and o.get("required") and not followup:
        if not re.search(o["required"], body, re.I):
            p.append(f"{b['company']} emails must mention {o['required_text']}")
        if o.get("forbidden") and re.search(o["forbidden"], body + " " + subject, re.I):
            p.append(f"{b['company']}: {o['forbidden_text']}")
    if o and o.get("details") and not followup:
        mine = {d for d, pat in o["details"].items() if re.search(pat, body, re.I)}
        if not mine - set(b.get("details_used_at_company", [])):
            p.append(f"use a detail no earlier {b['company']} email used (already used: {', '.join(b.get('details_used_at_company', [])) or 'none'})")
    allowed = PROFILE_NUMS | nums(b["role"]) | nums(b["applied_when"]) | {str(today().year)} | ({me.GRAD_YEAR} if me.GRAD_YEAR else set())
    if o:
        for f in o.get("approved_facts", []):
            allowed |= nums(f)
    for f in b["facts"]:
        allowed |= nums(f["fact"])
    unknown = sorted(x for x in nums(body) - allowed)
    if unknown:
        p.append(f"numbers not in the resume, role, date or saved facts: {', '.join(unknown)}")
    if not subject.strip() or not (followup and subject == b.get("subject")) and (len(subject) > 70 or len(subject.split()) > 9):
        p.append("subject should be short and plain")
    full, h = with_signature(body), html_with_signature(body)
    if not full.endswith(SIGNATURE) or h.count("<a ") != (1 if me.LINKEDIN else 0) or "border-top:2px solid" not in h:
        p.append("signature missing or malformed")
    return p


ORG_WORDS = me.org_rx(me.AFFILIATIONS)
REVEAL = r"\bprofile\b|research(ed|ing)?\s+(on\s+)?you|looked you up|look(ed)? into you|your bio\b|came across your|found (you|your|out)|according to|i read (that|about) you|online that you"


def affiliation_problems(b, body):
    aff, p = b.get("affiliation"), []
    said = [x for x in re.split(r"(?<=[.?!])\s+|\n+", body) if re.search(ORG_WORDS, x, re.I)]
    if not aff:
        return ["mentions an affiliation without a verified match: mention no organization"] if said else []
    if not said:
        return [f"verified {aff['org']} match: include one natural sentence early noting the connection"]
    if len(said) > 1:
        p.append("the affiliation gets exactly one sentence")
    paras = [x for x in body.strip().split("\n\n") if x.strip()]
    if not any(re.search(ORG_WORDS, x, re.I) for x in paras[:3]):
        p.append("put the affiliation sentence early in the email")
    if aff["org"] in MAIN_ORGS and not re.search(MAIN_ORGS[aff["org"]], said[0], re.I):
        p.append(f"name their organization correctly: {aff['org']}")
    if aff["org"] not in me.AFFILIATIONS and re.search(r"\bfellow\b|\bwe(?:'re| are) both\b", said[0], re.I):
        p.append(f"do not claim membership of {aff['org']}")
    if re.search(REVEAL, body, re.I):
        p.append("never say how the connection was found (profile, research, looked up): say only that you noticed it")
    return p


def batch_problems(items):
    probs = {i["email"]: [] for i in items}
    for j, a in enumerate(items):
        for b in items[:j]:
            if a["kind"] == "followup" and b["kind"] == "followup":
                continue
            if opener(a["body"]) and opener(a["body"]) == opener(b["body"]):
                probs[a["email"]].append(f"same opener as the draft to {b['email']}")
            if signoff(a["body"]).lower() == signoff(b["body"]).lower():
                probs[a["email"]].append(f"same sign-off as the draft to {b['email']}")
            if a["subject"].lower() == b["subject"].lower() and a["kind"] != "followup":
                probs[a["email"]].append(f"same subject as the draft to {b['email']}")
            sa, sb = skeleton(a["_c"], a["body"]), skeleton(b["_c"], b["body"])
            shared = shingles(sa, 7) & shingles(sb, 7)
            if shared:
                probs[a["email"]].append(f"shares the phrase '{sorted(shared)[0]}' with the draft to {b['email']}")
            elif difflib.SequenceMatcher(None, sa, sb).ratio() > 0.7:
                probs[a["email"]].append(f"reads too much like the draft to {b['email']}")
        for o in a.get("_used", []):
            if sentences(skeleton(a["_c"], a["body"])) & sentences(skeleton(a["_c"], o["core"])):
                probs[a["email"]].append("repeats a sentence from another draft to this company")
            if a.get("source") and a["source"] == o.get("source") and a["_tier"] == 1 and (override_for(a["_c"]["company"]) or {}).get("order") != "priority":
                probs[a["email"]].append("starred: use a different saved fact than earlier drafts to this company")
    return probs


def finish_drafts(written):
    plan = load_json("data/draft_briefs.json", {})
    briefs = {b["email"].lower(): b for b in plan.get("briefs", [])}
    contacts = {r["email"].lower(): r for r in read_csv("recruiters.csv")}
    items, pending, rejected = [], list(plan.get("queued", [])), {}
    for w in written:
        b = briefs.get(w["email"].lower())
        if not b:
            print(f"  SKIPPED {w['email']}: not in today's briefs (data/draft_briefs.json)")
            continue
        body = w["body"].strip()
        subject = (w.get("subject") or b.get("subject", "")).strip()
        if b["kind"] == "followup" and b.get("subject"):
            subject = b["subject"]
        items.append({"email": b["email"], "kind": b["kind"], "subject": subject, "body": body, "source": w.get("source", ""),
                      "_c": contacts.get(b["email"].lower(), {"name": b["name"], "company": b["company"]}),
                      "_used": b["used_at_company"], "_tier": b["tier"], "_b": b})
    bp = batch_problems(items)
    rows_now = read_csv("recruiters.csv")
    inbox1_used = {}
    for r in rows_now:
        if r["status"] == "drafted" and (r.get("drafted_at") or "")[:10] == today().isoformat():
            a = r.get("draft_account") or me.OUTREACH
            inbox1_used[a] = inbox1_used.get(a, 0) + 1
    st = state()
    tries = (st.get("followup_rewrites") or {}).get(today().isoformat(), {})
    for it in items:
        b = it["_b"]
        probs = voice_problems(b, it["subject"], it["body"], it["source"]) + bp[it["email"]]
        if probs and b["kind"] == "followup":
            it["body"], it["source"], probs, tries[it["email"]] = followup_autofix(b, it["subject"], it["body"], it["source"], probs, tries.get(it["email"], 0))
        if probs:
            rejected[it["email"]] = probs
            log_quality(it["email"], probs, True)
            continue
        c = it["_c"]
        pending.append({"to": b["email"], "name": b["name"], "company": b["company"], "mode": b["mode"], "kind": b["kind"] if b["kind"] in ("followup", "rewrite") else "first",
                        "contact_type": b["contact_type"], "subject": it["subject"], "core": it["body"],
                        "body": with_signature(it["body"]), "html_body": html_with_signature(it["body"]),
                        "hook_source": it["source"], "draft_id": b.get("draft_id", ""), "why": b["why_this_person"],
                        "role_title": b["role"], "alumni_source": b["alumni_source"] if b["alumni_confirmed"] else "",
                        "starred": "yes" if b["tier"] == 1 else "", "outreach_tier": "" if b["kind"] == "followup" else b["tier"],
                        "reply_to_message_id": b.get("reply_to_message_id", ""), "thread_id": b.get("thread_id", ""),
                        "account": me.OUTREACH})
    st = state()
    st["followup_rewrites"] = {today().isoformat(): tries}
    save_state(st)
    assign_accounts(pending, contacts, inbox1_used)
    missing = [b["email"] for b in briefs.values() if b["email"].lower() not in {i["email"].lower() for i in items}]
    save_json("data/drafts_pending.json", pending)
    s = state()
    s["unfilled_slots"] = max(0, plan.get("planned", 0) - len(pending))
    save_state(s)
    for e, p in rejected.items():
        print(f"  REJECTED {e}: {'; '.join(p)}")
    for e in missing:
        print(f"  NOT WRITTEN YET {e}")
    for i, d in enumerate(pending, 1):
        print(f"\n--- Draft {i}/{len(pending)} [{d.get('kind', 'first')} / tier {d.get('outreach_tier') or '-'} / {d['contact_type']}] to {d['name']} <{d['to']}> at {d['company']}")
        print(f"Why: {d['why']}")
        print(f"Subject: {d['subject']}\n\n{d['body']}\n({len(d['core'].split())} words + signature; source: {d['hook_source'] or 'general team curiosity, no company claim'})")
    print(f"\n{len(pending)} ready in data/drafts_pending.json, {len(rejected)} rejected (rewrite them in data/drafts_written.json and run python run.py draft again), {len(missing)} not written.")
    return pending


def supersede(emails):
    rows = {r["email"].lower(): r for r in read_csv("recruiters.csv")}
    arc = archive_bodies()
    pending = []
    for e in emails:
        c = rows.get(e.lower())
        o = override_for(c["company"]) if c else None
        why = ("not in recruiters.csv" if not c else f"status {c['status']}, not a waiting draft" if c["status"] != "drafted"
               else "already superseded" if c.get("superseded_draft_id") else f"draft already in {INBOX1}" if c.get("draft_account") == INBOX1
               else "no active exception with applications-account drafts" if not (o and o.get("inbox1_per_day"))
               else "no archived text" if e.lower() not in arc else "")
        if why:
            print(f"  SKIPPED {e}: {why}")
            continue
        core = arc[e.lower()]["core"]
        pending.append({"to": c["email"], "name": c["name"], "company": c["company"], "mode": c["mode"], "kind": "supersede",
                        "contact_type": c["contact_type"], "subject": c["draft_subject"], "core": core,
                        "body": with_signature(core), "html_body": html_with_signature(core), "hook_source": c.get("hook_source", ""),
                        "draft_id": "", "why": f"copy of outreach-account draft {c['draft_id']}, which becomes superseded", "role_title": c.get("role_title", ""),
                        "alumni_source": "", "starred": "yes", "outreach_tier": "", "reply_to_message_id": "", "thread_id": "",
                        "account": INBOX1, "inbox1_until": o["until"]})
    save_json("data/drafts_pending.json", pending)
    for p in pending:
        print(f"  COPY to {INBOX1}: {p['name']} <{p['to']}> | {p['subject']}")
    print(f"{len(pending)} copies in data/drafts_pending.json. Create each in {INBOX1} with create_draft (to, subject, body, htmlBody), write data/draft_results.json "
          "[{email, draft_id, kind: \"supersede\"}] and run python run.py ingest. Never delete, trash or change the outreach-account originals.")
    return pending


def write_briefs(briefs, queued, planned):
    save_json("data/draft_briefs.json", {"date": today().isoformat(), "planned": planned, "queued": queued, "briefs": briefs})
    save_json("data/drafts_pending.json", [])
    for b in briefs:
        extra = f" | facts: {len(b['facts'])}" + (" | fellow Alum confirmed" if b["alumni_confirmed"] else "")
        print(f"  BRIEF [{b['kind']} / tier {b['tier']}] {b['name']} ({b['title']}) at {b['company']} | {b['role'] or 'no role'}{extra}")
    print(f"\nWrote {len(briefs)} briefs to data/draft_briefs.json ({len(queued)} queued drafts carried as-is). Read style/message_style.md, write each email "
          f"in data/drafts_written.json as [{{email, subject, body (greeting through sign-off, no signature), source}}], then run python run.py draft again.")


def eligible_contacts(s):
    sup_emails, sup_companies = suppressed()
    eligible = [c for c in read_csv("recruiters.csv") if c["status"] == "found" and c["email"].lower() not in sup_emails
                and norm(c["company"]) not in sup_companies and not recently_contacted(c) and c.get("source") not in UNVALIDATED]
    for c in eligible:
        c["starred"] = "yes" if c["mode"] == "applied" and starred_company(c["company"]) else ""
    return eligible


def pick_pool(pool):
    apps = read_csv("applications.csv")
    return [c for c in pool if not re.search(SKIP_TITLES, c.get("title", ""), re.I) and not excluded_company(c["company"], apps)]


def preview():
    s = state()
    cap, why = daily_cap(s)
    rows = read_csv("recruiters.csv")
    waiting = sum(r["status"] in ("drafted", "followup_drafted") for r in rows)
    t1, base, _ = pick_tiers(eligible_contacts(s), daily_ceiling(), cap, rows, {}, lambda n: [])
    label = {0: "AFFILIATION: main", 1: "AFFILIATION: other organization", 2: "affiliation boost"}
    print(f"Next batch order (dry run, nothing written; base cap {cap}, {why}; {waiting} drafts still in Drafts are not counted):")
    for i, c in enumerate(t1 + base, 1):
        tag = label.get(affil_rank(c), "")
        tag = (f"{tag} ({c['affil_org']}, {c['affil_source_url']})" if tag else "") or (f"{override_name(c['company'])} exception" if override_for(c["company"]) else f"tier {classify(c)}")
        print(f"  {i}. {c['name']}, {c.get('title', '')} at {c['company']} | {tag}")
    picked = {c["email"] for c in t1 + base}
    recent = recent_out_companies(rows)
    rest = [c for c in pick_pool(eligible_contacts(s)) if c["email"] not in picked]
    if rest:
        print("Shortlisted but not picked:")
    for c in sorted(rest, key=lambda c: (affil_rank(c), classify(c), contact_rank(c)[0])):
        why_not = "company emailed in the last 7 days" if company_key(c) in recent and classify(c) != 1 else "starred: next stagger step not due yet" if classify(c) == 1 else "company limit or tier rules"
        aff = f", {c['affil_org']} verified" if affil_rank(c) < 3 else ""
        print(f"  - {c['name']} at {c['company']} (tier {classify(c)}{aff}): {why_not}")
    return t1 + base


def draft():
    if not settings.get("outreach_enabled"):
        print("Outreach is off (outreach_enabled is false in settings.json). Nothing was searched or drafted.")
        return []
    ingest_draft_results()
    written = load_json("data/drafts_written.json", None)
    if written is not None:
        plan = load_json("data/draft_briefs.json", {})
        if plan.get("date") != today().isoformat() and not any(b["kind"] == "rewrite" for b in plan.get("briefs", [])):
            print("STOP: data/drafts_written.json does not match today's briefs. Delete it and run python run.py draft for new briefs.")
            return []
        return finish_drafts(written)
    s = state()
    if s.get("last_track") != today().isoformat():
        print("STOP: run the Gmail scan and python run.py track first today (applications inbox + bounces).")
        return []
    only = exception_only()
    if is_weekend() and not only:
        save_json("data/drafts_pending.json", [])
        s["unfilled_slots"] = 0
        save_state(s)
        print("No drafting on weekends: no new drafts, no queue refill. Drafts folder stays as it is until Monday.")
        return []
    cap, why = daily_cap(s)
    if only:
        cap, why = 0, f"weekend exception: {', '.join(only)} drafts only, no queue refill, no follow-ups"
    stopped = set()
    eligible = eligible_contacts(s)
    if only:
        eligible = [c for c in eligible if override_name(c["company"]) in only]
    day = today().isoformat()
    used_today = {}
    rows = read_csv("recruiters.csv")
    for r in rows:
        if (r.get("last_contacted") == day and r["status"] not in ("found", "suppressed", "queued")) or r["status"] == "drafted":
            used_today[company_key(r)] = used_today.get(company_key(r), 0) + 1
    waiting_rows = [r for r in rows if r["status"] in ("drafted", "followup_drafted")]
    waiting = len(waiting_rows)
    waiting_t1 = sum(r["status"] == "drafted" and tier_of(r) == 1 for r in waiting_rows)
    made_today = s.get("drafts_by_day", {}).get(day, 0)
    ceiling = daily_ceiling()
    if only:
        room = max(0, min(ceiling - waiting, ceiling - made_today))
        base_room = 0
    elif s.get("approved_date"):
        room = base_room = max(0, ceiling - made_today) if cap else 0
    else:
        room = base_room = cap
    refill = take_queue(base_room, used_today, stopped)
    t1, base, fups = pick_tiers(eligible, room - len(refill), base_room - len(refill), rows, used_today, (lambda n: []) if only else followup_drafts)
    s = state()
    s["quota_status"] = {"date": day, "short": quota_report(day_quotas(), t1 + base, used_today, day_extras()),
                         "unverified": [f"{c['name']} <{c['email']}> ({c['company']}, {c.get('source') or 'apollo'})" for c in t1 + base if extra_company(c["company"])]}
    s["override_shortfall"] = {}
    for n, o in active_overrides().items():
        if o.get("order") != "priority" or (only and n not in only):
            continue
        due = max(0, override_day_limit(o) - sum(same_company(r["company"], n) and (r.get("drafted_at") or "")[:10] == day for r in rows))
        got = sum(override_name(c["company"]) == n for c in t1)
        if got < due:
            left = sum(override_name(c["company"]) == n and priority_group(c) is not None for c in eligible) - got
            s["override_shortfall"][n] = {"date": day, "due": due, "picked": got,
                                          "why": (f"daily draft ceiling of {ceiling} reached ({waiting} unsent drafts still in Drafts count toward it)" if got >= room
                                                  else f"only {got} eligible {n} contacts in priority groups 1-7 ({max(0, left)} more not picked); "
                                                       "find more with Apollo and Firecrawl, or report the shortfall")}
    save_state(s)
    print(f"\nDraft cap: {cap} ({why}); unsent drafts waiting: {waiting} ({waiting_t1} starred); made today: {made_today}; "
          f"room today: {room}; from queue: {len(refill)}; tier 1 starred: {len(t1)}; "
          + ", ".join(f"tier {t}: {sum(classify(c) == t for c in base)}" for t in (2, 3, 4))
          + f"; follow-ups: {len(fups)}; eligible new contacts: {len(eligible)}" + ("" if tier4_open(rows) else "; warning: 50+ general (tier 4) sends with almost no replies, review the drafts before sending more"))
    gap = max(0, base_room - len(refill) - len(t1) - len(base)) if s.get("approved_date") else max(0, cap - len(refill) - len(t1) - len(base))
    briefs = [brief(c) for c in t1 + base] + [brief(c, "followup") for c in fups]
    write_briefs(briefs, refill, len(refill) + len(briefs) + gap)
    s = state()
    s["unfilled_slots"] = gap
    save_state(s)
    for d in refill:
        print(f"\n--- Queued draft to {d['name']} <{d['to']}> at {d['company']} (same text, current signature)\nSubject: {d['subject']}\n\n{d['body']}")
    return briefs


FOLLOWUP_FALLBACK = ("Hi {first},\n\nI wanted to follow up on my earlier note. I know things get busy, so no pressure at all. If you ever have a few minutes "
                     "to share a bit about your team, I'd be grateful, and if you're not the right person, no worries.\n\nThanks again,")
FOLLOWUP_REWRITES = 3


def followup_autofix(b, subject, body, source, probs, tries):
    tries += 1
    if tries >= FOLLOWUP_REWRITES:
        body, source = FOLLOWUP_FALLBACK.format(first=b["first_name"]), ""
        probs = voice_problems(b, subject, body, "")
        log_quality(b["email"], [f"follow-up auto-fixed with the standard text after {tries} failed rewrites"], False)
    return body, source, probs, tries


def followup_hold(c, apps, sup_emails):
    if contact_banned(c["company"], c["email"]):
        return "past employer: never contacted"
    if c["email"].lower() in sup_emails or company_suppressed(c["company"], suppressed()[1]):
        return "on the suppression list"
    if interviewing(c["company"], apps):
        return f"active interview or assessment at {c['company']}"
    role = c.get("role_title") or (application_for(c["company"]) or {}).get("role", "")
    if role and any(same_company(a["company"], c["company"]) and a["status"] == "rejected" and norm(a["role"]) == norm(role) for a in apps):
        return f"role rejected: {role}"
    return ""


def followup_plan(rows=None, apps=None):
    from track import followups
    rows = read_csv("recruiters.csv") if rows is None else rows
    apps = read_csv("applications.csv") if apps is None else apps
    sup_emails, _ = suppressed()
    by = {r["email"].lower(): r for r in rows}
    due, lookups, held = [], [], []
    for f in followups(rows):
        c = by[f["email"].lower()]
        why = followup_hold(c, apps, sup_emails)
        if why:
            held.append({"name": c["name"], "email": c["email"], "company": c["company"], "reason": why})
        elif not c.get("sent_message_id") or not c.get("draft_subject"):
            lookups.append({"name": c["name"], "email": c["email"], "company": c["company"],
                            "account": c.get("sent_from") or c.get("draft_account") or me.OUTREACH,
                            "missing": [k for k in ("sent_message_id", "draft_subject") if not c.get(k)],
                            "search": f"in:sent to:{c['email']}"})
        else:
            due.append(c)
    return due, lookups, held


def followup_drafts(slots):
    return followup_plan()[0][:max(0, slots)]


def ingest_followup_lookups():
    res = load_json("data/followup_lookup_results.json", None)
    if res is None:
        return 0
    rows = read_csv("recruiters.csv")
    by = {r["email"].lower(): r for r in rows}
    n = 0
    for x in res:
        c = by.get((x.get("email") or "").lower())
        if not c or c["status"] != "sent":
            continue
        if x.get("message_id") and not c.get("sent_message_id"):
            c["sent_message_id"], n = x["message_id"], n + 1
        if x.get("thread_id") and not c.get("thread_id"):
            c["thread_id"] = x["thread_id"]
        if x.get("subject") and not c.get("draft_subject"):
            c["draft_subject"] = re.sub(r"^\s*(re|fwd?)\s*:\s*", "", x["subject"], flags=re.I)
    write_csv("recruiters.csv", CONTACT_COLS, rows)
    archive("data/followup_lookup_results.json")
    return n


def followup_briefs():
    if not settings.get("outreach_enabled"):
        print("Outreach is off (outreach_enabled is false in settings.json). Nothing was searched or drafted.")
        return []
    s = state()
    if s.get("last_track") != today().isoformat():
        print("STOP: run the Gmail scan and python run.py track first today.")
        return []
    if is_weekend():
        save_json("data/drafts_pending.json", [])
        print("No drafting on weekends: follow-ups due today are drafted in the next weekday run and sent first thing in the next send window.")
        return []
    fixed = ingest_followup_lookups()
    due, lookups, held = followup_plan()
    save_json("data/followup_lookups.json", lookups)
    s = state()
    s["followup_status"] = {"date": today().isoformat(), "due": len(due) + len(lookups), "lookups": lookups, "held": held}
    save_state(s)
    briefs = [brief(c, "followup") for c in due]
    write_briefs(briefs, [], len(briefs))
    print(f"FOLLOW-UPS FIRST: {len(briefs)} briefs, {fixed} filled from Sent lookups, {len(lookups)} still need a Sent lookup "
          f"(data/followup_lookups.json: search Sent in the named account, write data/followup_lookup_results.json "
          f"[{{email, message_id, thread_id, subject}}], rerun python run.py followups), {len(held)} held by an exception.")
    for h in held:
        print(f"  HELD {h['name']} ({h['company']}): {h['reason']}")
    return briefs


def take_queue(slots, used, stopped):
    rows = {r["email"].lower(): r for r in read_csv("recruiters.csv")}
    apps = read_csv("applications.csv")
    sup_emails, _ = suppressed()
    keep, out = [], []
    queue = sorted(load_json("data/queue.json", []), key=lambda q: (-company_priority(q["company"]), contact_rank(rows[q["to"].lower()])[0] if q["to"].lower() in rows else 99))
    for q in queue:
        r = rows.get(q["to"].lower())
        role_rejected = any(same_company(a["company"], q["company"]) and a["status"] == "rejected" and norm(a["role"]) == norm(q.get("role_title", ""))
                            for a in apps if q.get("role_title"))
        if (not r or r["status"] != "queued" or q["to"].lower() in sup_emails or excluded_company(q["company"], apps)
                or company_key(r) in stopped or role_rejected):
            print(f"Dropped from queue: {q['name']} at {q['company']} (status {r and r['status']}, rejected role {role_rejected})")
            continue
        keep.append(q)
    for limit in (1, MAX_PER_COMPANY_PER_DAY):
        for q in keep:
            k = company_key(rows[q["to"].lower()])
            if len(out) < slots and used.get(k, 0) < limit and all(o["to"] != q["to"] for o in out):
                used[k] = used.get(k, 0) + 1
                out.append(dict(q, body=with_signature(q["core"]), html_body=html_with_signature(q["core"]), draft_id=""))
    save_json("data/queue.json", keep)
    return out


def redraft():
    sup_emails, sup_companies = suppressed()
    current = [c for c in read_csv("recruiters.csv") if c["status"] == "drafted" and c["draft_id"]
               and c["email"].lower() not in sup_emails and norm(c["company"]) not in sup_companies]
    write_briefs([brief(c, "rewrite") for c in current], [], len(current))
    print("These are rewrites of drafts already in Gmail: after python run.py draft passes, update_draft each draft_id (no new drafts).")
    return current


def resign():
    pending = load_json("data/drafts_pending.json", [])
    for d in pending:
        core = d.get("core") or d["body"].split("\n" + me.NAME + "\n")[0]
        d["core"], d["body"], d["html_body"] = core, with_signature(core), html_with_signature(core)
    save_json("data/drafts_pending.json", pending)
    print(f"Re-applied the current signature to {len(pending)} saved drafts; message text unchanged. Push with update_draft.")
    return pending


def approve():
    s = state()
    s.setdefault("approved_date", today().isoformat())
    save_state(s)
    print(f"Outreach approved on {s['approved_date']}. It now drafts up to {daily_ceiling()} new first emails a day (daily_email_ceiling in settings.json) plus follow-ups. Nothing is sent until you queue it.")
