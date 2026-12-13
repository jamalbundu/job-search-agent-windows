import datetime
import re

from common import (ALUMNI_ORG, CONTACT_COLS, MAIN_ORGS, EXTRA_ORGS, FIRECRAWL_MONTHLY_BUDGET, AFFIL_LOW_BUDGET_SHARE, AFFIL_MAX_CALLS, AFFIL_MAX_CANDIDATES,
                    AFFIL_RECHECK_DAYS, AFFIL_SIGNALS, MAIN_ORG, OTHER_ORGS, load_json, save_json, read_csv, write_csv, state, save_state,
                    starred_company, today)

ORGS = {**MAIN_ORGS, **OTHER_ORGS}


def low_budget(s):
    import vault
    return FIRECRAWL_MONTHLY_BUDGET - vault.firecrawl(s)["used"] < AFFIL_LOW_BUDGET_SHARE * FIRECRAWL_MONTHLY_BUDGET


def priority(c):
    return starred_company(c["company"]) or c.get("tier") == "1"


def checked_recently(c, day):
    import vault
    dates = [c.get("affil_checked_date", ""), str(vault.props(vault.note("Contacts", c["name"])).get("affil_checked_date") or "")]
    last = max(d[:10] for d in dates)
    return bool(last) and (day - datetime.date.fromisoformat(last)).days < AFFIL_RECHECK_DAYS


def queries(c, main_org_only):
    n, co = f'"{c["name"]}"', f'"{c["company"]}"'
    q = [f'{n} {co} "{MAIN_ORG}"', f'{n} "{MAIN_ORG}" alumni chapter']
    if not main_org_only and EXTRA_ORGS:
        q.append(f"{n} (" + " OR ".join(f'"{o}"' for o in EXTRA_ORGS)
                 + ")")
    return q


def shortlist(day=None):
    import outreach
    import settings
    day = day or today()
    if not settings.get("affiliation_check"):
        req = {"date": day.isoformat(), "mode": "off (affiliation_check is false in settings.json)",
               "max_calls_per_candidate": AFFIL_MAX_CALLS, "candidates": []}
        save_json("data/affil_requests.json", req)
        return req
    s = state()
    main_org_only = low_budget(s)
    pool = outreach.pick_pool(outreach.eligible_contacts(s))
    only = outreach.exception_only()
    if only:
        pool = [c for c in pool if outreach.override_name(c["company"]) in only]
    pool.sort(key=lambda c: (outreach.classify(c), outreach.contact_rank(c)[0]))
    if main_org_only:
        pool = [c for c in pool if priority(c)]
    todo = [c for c in pool if not checked_recently(c, day)][:AFFIL_MAX_CANDIDATES]
    req = {"date": day.isoformat(), "mode": "main-org-only, priority companies only (Firecrawl under 15% left)" if main_org_only else "full",
           "max_calls_per_candidate": AFFIL_MAX_CALLS,
           "candidates": [{"email": c["email"], "name": c["name"], "company": c["company"], "title": c.get("title", ""),
                           "location": c.get("location", ""), "queries": queries(c, main_org_only)} for c in todo]}
    save_json("data/affil_requests.json", req)
    return req


def verdict(r):
    org = next((o for o in ORGS if o.lower() == str(r.get("org", "")).strip().lower()), "")
    url = str(r.get("source_url", "")).strip()
    if r.get("confidence") != "verified":
        return org, url, ""
    if not org:
        return "", "", f"unknown organization {r.get('org')!r}"
    if not re.match(r"https?://", url) or "linkedin." in url.lower():
        return "", "", "needs a public non-LinkedIn source URL"
    if r.get("second_signal") not in AFFIL_SIGNALS:
        return "", "", f"needs a second signal ({', '.join(AFFIL_SIGNALS)}); a name match alone never counts"
    if not str(r.get("evidence", "")).strip():
        return "", "", "needs the page text that names the person and the organization"
    return org, url, "ok"


def ingest(res, day=None):
    import vault
    day = (day or today()).isoformat()
    rows = read_csv("recruiters.csv")
    by = {r["email"].lower(): r for r in rows}
    out, calls = [], 0
    for r in res.get("people", []):
        c = by.get(str(r.get("email", "")).lower())
        if not c:
            out.append(f"SKIPPED {r.get('email')}: not in recruiters.csv")
            continue
        n = int(r.get("calls") or 0)
        calls += n
        org, url, ok = verdict(r)
        verified = ok == "ok"
        c.update({"affil_org": org if verified else "", "affil_confidence": "verified" if verified else "none",
                  "affil_source_url": url if verified else "", "affil_chapter": str(r.get("chapter", "")).strip() if verified else "",
                  "affil_checked_date": day})
        if verified and ALUMNI_ORG and org == ALUMNI_ORG and c.get("alumni") != "yes":
            c["alumni"], c["alumni_source"] = "yes", f"public page {url}"
        line = f"{c['name']} ({c['company']}): " + (f"VERIFIED {org} | {url}" if verified else "no match")
        if ok not in ("ok", ""):
            line += f" | claimed match REJECTED: {ok}"
        if n > AFFIL_MAX_CALLS:
            line += f" | WARNING: {n} Firecrawl calls (cap {AFFIL_MAX_CALLS})"
        out.append(line)
    write_csv("recruiters.csv", CONTACT_COLS, rows)
    s = state()
    g = s.get("affil_firecrawl") or {}
    if g.get("date") != day:
        g = {"date": day, "calls": 0, "credits": 0, "checked": 0}
    credits = int(res.get("credits") or 0)
    g.update({"calls": g["calls"] + calls, "credits": g["credits"] + credits, "checked": g["checked"] + len(res.get("people", []))})
    s["affil_firecrawl"] = g
    save_state(s)
    if credits:
        import outreach
        only = outreach.exception_only()
        vault.record_firecrawl(credits, only[0] if len(only) == 1 else "")
    for c in rows:
        if c.get("affil_checked_date") == day and c.get("name"):
            path = vault.note("Contacts", c["name"])
            vault.set_props(path, {"company": f"[[{c['company']}]]", "email": c["email"], "title": c.get("title", ""),
                                   "affil_org": c["affil_org"], "affil_confidence": c["affil_confidence"],
                                   "affil_source_url": c["affil_source_url"], "affil_checked_date": day}, "Contact")
            vault.link_contact(path, c["company"])
    vault.refresh_graph()
    return out


def run():
    from outreach import archive
    res = load_json("data/affil_results.json", None)
    if res is not None:
        print("\n".join(ingest(res)) or "no results")
        archive("data/affil_results.json")
    req = shortlist()
    print(f"\nAffiliation check ({req['mode']}): {len(req['candidates'])} shortlisted candidates not checked in the last {AFFIL_RECHECK_DAYS} days "
          f"-> data/affil_requests.json")
    for c in req["candidates"]:
        print(f"  {c['name']}, {c['title']} at {c['company']}")
    if req["candidates"]:
        print("Run each candidate's queries with firecrawl_search (at most 3 Firecrawl calls per person, never LinkedIn), write data/affil_results.json "
              '{"credits": N, "people": [{email, org, confidence (verified|none), source_url, evidence, second_signal (company|school|city|role), chapter, calls}]} '
              "for every candidate, then run python run.py affiliation again.")
    return req
