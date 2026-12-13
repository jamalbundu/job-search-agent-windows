import datetime
import re

import me

from common import (ROLE_COLS, company_suppressed, load_json, norm_url, read_csv, save_json, same_company, state, save_state,
                    suppressed, tier, tier1_name, today, write_csv)

PAGES_PER_DAY = 6
TIER1_PAGES_PER_DAY = 4
DEEP_READS_PER_DAY = 10
import settings

MIN_TOP_PAY = settings.get("pay_tier_high")
T1_PAY = MIN_TOP_PAY
T2_PAY = settings.get("pay_tier_mid")
CAREERS = "data/career_pages.json"
REQUESTS = "data/discovery_requests.json"
RESULTS = "data/discovery_results.json"
ALIASES = {"nyc": "new york, ny", "sf": "san francisco, ca"}

CITY_LIBRARY = {
    "New York": r"\b(new york|nyc|manhattan|brooklyn|queens|bronx|long island city|staten island|white plains|yonkers|purchase)\b|\b(jersey city|hoboken|newark|weehawken|secaucus|princeton|edison|iselin|morristown|florham park|parsippany)\b.*\b(nj|new jersey)\b|\b(stamford|greenwich|norwalk)\b.*\b(ct|connecticut)\b",
    "DC": r"\bwashington,? d\.?c\b|\bd\.?c\.?$|\b(dc|washington dc)\b",
    "Northern Virginia": r"\b(arlington|alexandria|fairfax|mclean|tysons|vienna|reston|herndon|chantilly|ashburn|sterling|leesburg|dulles|falls church|annandale|springfield|manassas|centreville|crystal city|rosslyn|ballston|woodbridge|gainesville|lorton|merrifield|oakton|burke|fair oaks|great falls|haymarket|dumfries|quantico|stafford|bristow|lansdowne|purcellville|south riding|loudoun|prince william)\b.*\b(va|virginia)\b|\bnorthern virginia\b|\bnova\b",
    "Richmond": r"\b(richmond|glen allen|henrico|chesterfield|midlothian|short pump|mechanicsville)\b.*\b(va|virginia)\b",
    "Charlotte": r"\b(charlotte|concord|gastonia|huntersville|matthews|mooresville|cornelius|mint hill|indian trail|monroe)\b.*\b(nc|north carolina)\b|\b(rock hill|fort mill)\b.*\b(sc|south carolina)\b",
    "Dallas": r"\b(dallas|plano|frisco|irving|richardson|addison|fort worth|westlake|mckinney|allen|carrollton|las colinas|coppell|grapevine|southlake|denton|garland|lewisville|arlington)\b.*\b(tx|texas)\b|\bdfw\b",
    "Austin": r"\b(austin|round rock|cedar park|georgetown|pflugerville|san marcos|leander|kyle)\b.*\b(tx|texas)\b",
    "Houston": r"\b(houston|the woodlands|sugar land|katy|pearland|cypress|humble|league city|missouri city|conroe|baytown|spring|pasadena)\b.*\b(tx|texas)\b",
    "Atlanta": r"\b(atlanta|alpharetta|marietta|norcross|duluth|sandy springs|kennesaw|decatur|smyrna|roswell|peachtree corners|johns creek|dunwoody|buckhead|lawrenceville|suwanee|cumming)\b.*\b(ga|georgia)\b",
    "Chicago": r"\b(chicago|naperville|schaumburg|oak brook|evanston|lisle|rosemont|downers grove|deerfield|northbrook|itasca|rolling meadows|arlington heights|des plaines|skokie|oak park|elmhurst|lombard)\b.*\b(il|illinois)\b",
    "Raleigh-Durham": r"\b(raleigh|durham|cary|morrisville|chapel hill|apex|holly springs|wake forest|garner|knightdale)\b.*\b(nc|north carolina)\b|\bresearch triangle\b",
    "Remote": r"\bremote\b",
}
CITY_LIBRARY.update({
    "San Francisco Bay Area": r"\b(san francisco|oakland|san jose|palo alto|mountain view|sunnyvale|santa clara|menlo park|redwood city|cupertino|fremont|berkeley|south san francisco|san mateo|foster city|milpitas|los gatos)\b|\bbay area\b|\bsilicon valley\b",
    "Seattle": r"\b(seattle|bellevue|redmond|kirkland|bothell|renton|tacoma)\b",
    "Boston": r"\b(boston|cambridge|somerville|waltham|burlington|woburn|quincy|needham|lexington)\b.*\b(ma|massachusetts)\b",
    "Los Angeles": r"\b(los angeles|santa monica|el segundo|culver city|pasadena|burbank|irvine|long beach|playa vista|glendale)\b",
    "San Diego": r"\b(san diego|carlsbad|la jolla)\b",
    "Denver": r"\b(denver|boulder|englewood|aurora|lakewood|littleton|broomfield)\b.*\b(co|colorado)\b",
    "Philadelphia": r"\b(philadelphia|king of prussia|conshohocken|wayne|malvern|radnor)\b.*\b(pa|pennsylvania)\b",
    "Pittsburgh": r"\bpittsburgh\b",
    "Miami": r"\b(miami|fort lauderdale|boca raton|coral gables|doral)\b.*\b(fl|florida)\b",
    "Orlando": r"\b(orlando|lake mary|winter park)\b.*\b(fl|florida)\b",
    "Tampa": r"\b(tampa|st\.? petersburg|clearwater)\b.*\b(fl|florida)\b",
    "Minneapolis": r"\b(minneapolis|st\.? paul|bloomington|eden prairie|plymouth)\b.*\b(mn|minnesota)\b",
    "Phoenix": r"\b(phoenix|scottsdale|tempe|chandler|mesa|gilbert)\b.*\b(az|arizona)\b",
    "Nashville": r"\b(nashville|franklin|brentwood)\b.*\b(tn|tennessee)\b",
    "Salt Lake City": r"\b(salt lake city|lehi|draper|sandy|provo|orem|south jordan)\b.*\b(ut|utah)\b",
    "Portland": r"\b(portland|beaverton|hillsboro)\b.*\b(or|oregon)\b",
    "Columbus": r"\b(columbus|dublin|new albany)\b.*\b(oh|ohio)\b",
    "Detroit": r"\b(detroit|ann arbor|troy|southfield|dearborn|auburn hills)\b.*\b(mi|michigan)\b",
    "St. Louis": r"\b(st\.? louis|clayton)\b.*\b(mo|missouri)\b",
    "Kansas City": r"\b(kansas city|overland park)\b",
    "Indianapolis": r"\b(indianapolis|carmel)\b.*\b(in|indiana)\b",
    "Cleveland": r"\bcleveland\b.*\b(oh|ohio)\b",
    "Baltimore": r"\bbaltimore\b",
})


def custom_city(name):
    parts = [p.strip() for p in name.lower().split(",")]
    pat = r"\b" + re.escape(parts[0]) + r"\b"
    if len(parts) > 1 and parts[1]:
        pat += r".*\b" + re.escape(parts[1]) + r"\b"
    return pat


def build_top_cities():
    import settings
    lib = {k.lower(): k for k in CITY_LIBRARY}
    out = {}
    for name in settings.get("top_cities"):
        key = lib.get(name.strip().lower())
        out[key or name.strip()] = CITY_LIBRARY[key] if key else custom_city(name)
    return out


TOP_CITIES = build_top_cities()
METROS = {k: v for k, v in TOP_CITIES.items() if k != "Remote"}

def metros(loc):
    found = []
    for part in re.split(r";|\n|\||/", (loc or "").lower()):
        part = ALIASES.get(part.strip(), part.strip())
        for name, pat in METROS.items():
            if name not in found and re.search(pat, part):
                found.append(name)
    return found


def top_cities(loc):
    found = []
    for part in re.split(r";|\n|\||/", (loc or "").lower()):
        part = ALIASES.get(part.strip(), part.strip())
        for name, pat in TOP_CITIES.items():
            if name not in found and re.search(pat, part):
                found.append(name)
    return found


def region_of(loc):
    return ""


def effective_pay(r, pay):
    try:
        lo, hi = int(r.get("pay_low") or 0), int(r.get("pay_high") or 0)
    except ValueError:
        lo = hi = 0
    if lo and hi:
        return (lo + hi) // 2
    return hi or pay_top(posted_pay(r, pay))


def role_tier(r, pay):
    p = effective_pay(r, pay)
    if top_cities(r.get("location", "")):
        return 1 if p >= T1_PAY else 2 if p >= T2_PAY else 5
    return 3 if p >= T1_PAY else 4 if p >= T2_PAY else 5


def pay_top(text):
    if not text:
        return 0
    t = text.lower().replace(",", "")
    nums = [float(n) * (1000 if k else 1) for n, k in re.findall(r"(\d+(?:\.\d+)?)\s*(k)?\b", t)]
    nums = [n for n in nums if n >= 10]
    if not nums:
        return 0
    top = max(nums)
    if re.search(r"/\s*h(ou)?r|hourly|per hour|an hour", t):
        top *= 2080
    return int(top)


def posted_pay(r, pay):
    return r.get("pay_range") or pay.get("posted", {}).get(r["url"], {}).get("pay", "")


def applied_roles():
    import vault
    from track import title_match
    out = []
    for a in read_csv("applications.csv"):
        out.append((a["company"], a["role"]))
    for company, role, *_ in vault.company_applications():
        out.append((company, role))
    return [(c, r) for c, r in out if r], title_match


def city_of(r):
    found = metros(r["location"])
    if found:
        return found[0]
    from jobs import us_location
    parts = [x.strip() for x in re.split(r";|\n|\|", r["location"] or "") if x.strip()]
    first = next((x for x in parts if us_location(x)), parts[0] if parts else "")
    if not first or re.search(r"remote", first, re.I):
        return "Remote"
    return {"nyc": "New York, NY", "sf": "San Francisco, CA", "san francisco": "San Francisco, CA", "la": "Los Angeles, CA", "seattle": "Seattle, WA"}.get(first.lower(), first)


def tier_one_label(r, pay):
    return "tier 1" if role_tier(r, pay) == 1 else None


def candidates(roles, pay, seen_urls):
    from jobs import us_location
    from pay import display as pay_display
    applied, title_match = applied_roles()
    _, sup = suppressed()
    first, second = [], []
    for r in roles:
        if r["status"] not in ("new", "open") or r["url"] in seen_urls or company_suppressed(r["company"], sup) or not us_location(r["location"]):
            continue
        if any(same_company(r["company"], c) and title_match(r["title"], t) for c, t in applied):
            continue
        label = tier_one_label(r, pay)
        if label:
            first.append(dict(r, cities=top_cities(r["location"]), pay_label=pay_display(r)))
        else:
            second.append(dict(r, cities=[city_of(r)], pay_label=pay_display(r)))
    newest = lambda rs: sorted(rs, key=lambda r: r["posted_date"], reverse=True)
    return newest(first), newest(second)


def line(r):
    return f"- {r['company']}: {r['title']} | {r['location']} | {r['posted_date']} | {r['pay_label']} | {r['url']}"


def digest_lines(roles, pay, seen_urls):
    first, second = candidates(roles, pay, seen_urls)
    lines = [f"TIER 1: top city ({', '.join(TOP_CITIES)}); pay ${T1_PAY // 1000}K+, posted top of range or estimate ({len(first)})"]
    for city in TOP_CITIES:
        group = [r for r in first if city in r["cities"]]
        if group:
            lines.append(f"{city} ({len(group)}):")
            lines += [line(r) for r in group]
    if not first:
        lines.append("- None")
    lines.append(f"TIERS 2-5: every other role in the US or remote US, grouped by city ({len(second)})")
    cities = {}
    for r in second:
        cities.setdefault(r["cities"][0], []).append(r)
    for city, group in sorted(cities.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        lines.append(f"{city} ({len(group)}):")
        lines += [line(r) for r in group]
    if not second:
        lines.append("- None")
    return first, second, lines


def deep_targets(roles, pay, s):
    done = set(s.get("deep_read", []))
    applied, title_match = applied_roles()
    _, sup = suppressed()
    out = []
    for r in sorted(roles, key=lambda r: r["posted_date"], reverse=True):
        if r["status"] not in ("new", "open") or r["url"] in done or not top_cities(r["location"]) or pay_top(posted_pay(r, pay)) >= MIN_TOP_PAY:
            continue
        if company_suppressed(r["company"], sup) or any(same_company(r["company"], c) and title_match(r["title"], t) for c, t in applied):
            continue
        out.append({"company": r["company"], "title": r["title"], "location": r["location"], "url": r["url"]})
    return out[:DEEP_READS_PER_DAY]


def requests():
    import vault
    s = state()
    pages = load_json(CAREERS, {})
    from common import targets
    fresh = [t for t in targets() if t not in pages]
    for t in fresh:
        pages[t] = {"url": "", "verified": False, "fails": 1}
    if fresh:
        save_json(CAREERS, pages)
    cache_only = vault.research_mode(s) == "cache-only"
    order = sorted(pages.items(), key=lambda kv: kv[1].get("last_checked", ""))
    metro_first = sorted(order, key=lambda kv: (not kv[1].get("metro_search"), kv[1].get("last_checked", "")))
    todo, seen = [], set()
    if not cache_only:
        for c, p in [kv for kv in metro_first if kv[1].get("metro_search")][:TIER1_PAGES_PER_DAY] + order:
            if c not in seen and len(todo) < PAGES_PER_DAY + TIER1_PAGES_PER_DAY:
                url = p.get("metro_search") if p.get("metro_search") and len(todo) < TIER1_PAGES_PER_DAY else p["url"]
                todo.append({"company": c, "url": url, "verified": p.get("verified", False), "find_new_url": p.get("fails", 0) >= 1})
                seen.add(c)
    from common import read_csv as _rc
    deep = [] if cache_only else deep_targets(_rc("roles.csv"), load_json("data/pay.json", {}), s)
    save_json(REQUESTS, {"date": today().isoformat(), "pages": todo, "deep": deep, "cache_only": cache_only, "metros": list(TOP_CITIES),
                         "rules": f"list pages: every {me.LEVEL} {me.ROLE_FAMILY} role ({me.ROLE_TITLE} or a closely related title at that level), any US or remote location, copy location and pay exactly as shown; a page with an empty url or find_new_url true has no known careers page yet: find the official one with one firecrawl_search, scrape it, and report it as new_url; deep: read each job page once and report its posted pay and full location"})
    print(f"Role discovery: {len(todo)} career list pages and {len(deep)} tier-1 job pages to read today"
          + (" (Firecrawl at 80%: cache-only, nothing read)" if cache_only else "")
          + ". List pages: firecrawl_scrape once each. Job pages: firecrawl_scrape once each. Write data/discovery_results.json, then run python run.py discover again.")
    return todo


def ingest(res):
    from jobs import us_location, wanted_title
    pages = load_json(CAREERS, {})
    day = today().isoformat()
    for p in res.get("pages", []):
        cur = pages.setdefault(p["company"], {"url": p.get("url", "")})
        if p.get("new_url"):
            cur["url"], cur["verified"], cur["fails"] = p["new_url"], True, 0
        elif p.get("ok"):
            cur["verified"], cur["fails"] = True, 0
        else:
            cur["fails"] = cur.get("fails", 0) + 1
        cur["last_checked"] = day
    save_json(CAREERS, pages)
    roles = read_csv("roles.csv")
    by_url = {norm_url(r["url"]) for r in roles}
    _, sup = suppressed()
    added, rejected = 0, []
    for r in res.get("roles", []):
        why = ("missing url" if not r.get("url") else f"title is not a {me.LEVEL} {me.ROLE_FAMILY} role" if not wanted_title(r.get("title", ""))
               else "not in the US or remote US" if not us_location(r.get("location", ""))
               else "suppressed company" if company_suppressed(r.get("company", ""), sup) else "")
        if why:
            rejected.append(f"{r.get('company', '?')}: {r.get('title', '?')} ({why})")
            continue
        if norm_url(r["url"]) in by_url:
            continue
        roles.append({"company": r["company"], "title": r["title"], "location": r["location"], "url": r["url"], "sources": "career page",
                      "posted_date": r.get("posted_date") or day, "pay_range": r.get("pay", ""), "tier": tier(r["company"]), "status": "new",
                      "first_seen": datetime.datetime.now().isoformat(timespec="seconds")})
        by_url.add(norm_url(r["url"]))
        added += 1
    s = state()
    by = {norm_url(r["url"]): r for r in roles}
    for d in res.get("deep", []):
        r = by.get(norm_url(d.get("url", "")))
        if r:
            if d.get("pay") and re.search(r"\d", d["pay"]) and not r.get("pay_range"):
                r["pay_range"] = d["pay"]
            if d.get("location"):
                r["location"] = d["location"]
        s.setdefault("deep_read", []).append(d.get("url", ""))
    save_state(s)
    try:
        import pay as _pay
        _pay.refresh(roles, fetch=True, limit=150)
    except Exception as e:
        print(f"Pay ladder failed for new roles (they keep pay: unknown until the next run): {e!r}")
    write_csv("roles.csv", ROLE_COLS, roles)
    for x in rejected:
        print(f"REJECTED: {x}")
    print(f"Role discovery: {added} new roles from career pages, {len(rejected)} rejected, {len(res.get('pages', []))} list pages and {len(res.get('deep', []))} job pages recorded")


def run():
    res = load_json(RESULTS, None)
    if res is None:
        return requests()
    ingest(res)
    from outreach import archive
    archive(RESULTS)
    s = state()
    s["last_discovery"] = today().isoformat()
    save_state(s)
    import vault
    vault.sync_roles()
