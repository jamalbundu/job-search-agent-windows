import datetime
import html
import json
import os
import re
import subprocess

import requests

from common import (ROLE_COLS, company_suppressed, USER_ROLE_STATUSES, load_json, suppressed, norm, norm_url, path, read_csv, save_json, save_state, state,
                    tier, today, write_csv)

import settings

SOURCES = {s["name"]: s["url"] for s in settings.get("sources")}

NON_US = r"canada|\buk\b|united kingdom|india|europe|emea|apac|latam|mexico|germany|ireland|poland|brazil|london|toronto|vancouver|singapore|japan|china|israel|australia|netherlands|spain|france|philippines|costa rica|argentina|colombia"
ROLE_INCLUDE = settings.get("titles_include")
ROLE_EXCLUDE = settings.get("titles_exclude")
LOCATION_ALIASES = {"nyc": "new york", "new york city": "new york", "sf": "san francisco", "remote in usa": "remote",
                    "remote usa": "remote", "remote us": "remote", "united states": "remote"}


def wanted_location(loc):
    from discover import top_cities
    for part in re.split(r";|\n", loc.lower()):
        part = part.strip()
        if "remote" in part and re.search(NON_US, part):
            continue
        if top_cities(part):
            return True
    return False


US_STATES = r"al|ak|az|ar|ca|co|ct|de|dc|fl|ga|hi|id|il|in|ia|ks|ky|la|me|md|ma|mi|mn|ms|mo|mt|ne|nv|nh|nj|nm|ny|nc|nd|oh|ok|or|pa|ri|sc|sd|tn|tx|ut|vt|va|wa|wv|wi|wy"
US_NAMES = (r"united states|\busa?\b|\bu\.s\.|\b(nyc|sf|la|bay area|silicon valley|washington,? d\.?c)\b|alabama|alaska|arizona|arkansas|california|colorado|"
            r"connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|"
            r"minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|new york|north carolina|north dakota|ohio|"
            r"oklahoma|oregon|pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|"
            r"wisconsin|wyoming")


def us_location(loc):
    for part in re.split(r";|\n|\|", (loc or "").lower()):
        part = part.strip()
        if not part or re.search(NON_US, part):
            continue
        if "remote" in part or re.search(rf",\s*({US_STATES})\b", part) or re.search(US_NAMES, part):
            return True
    return False


def wanted_title(title):
    t = title.lower()
    return bool(re.search(ROLE_INCLUDE, t)) and not re.search(ROLE_EXCLUDE, norm(t))


def clean(s):
    s = re.sub(r"<summary>.*?</summary>", "", s or "", flags=re.S)
    s = re.sub(r"</?br\s*/?>", "; ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s).replace("**", "")
    return re.sub(r"\s+", " ", s).strip(" ;")


def href(cell):
    m = re.search(r'href="([^"]+)"', cell or "")
    return m.group(1) if m else ""


def age_to_date(age):
    m = re.match(r"(\d+)\s*(mo|h|d|w|m)", (age or "").strip().lower())
    if not m:
        return ""
    n, unit = int(m.group(1)), m.group(2)
    days = {"h": 0, "d": n, "w": 7 * n, "mo": 30 * n, "m": 30 * n}[unit]
    return (today() - datetime.timedelta(days=days)).isoformat()


def month_day_to_date(s):
    try:
        d = datetime.datetime.strptime(s.strip() + f" {today().year}", "%b %d %Y").date()
    except ValueError:
        return ""
    if d > today() + datetime.timedelta(days=1):
        d = d.replace(year=d.year - 1)
    return d.isoformat()


def row(company, title, location, url, source, posted, pay=""):
    return {"company": company, "title": title, "location": location, "url": url, "source": source,
            "posted_date": posted, "pay_range": pay}


def parse_md_tables(text, source):
    rows, cols, last = [], None, ""
    for line in text.splitlines():
        if not line.startswith("|"):
            if not line.strip():
                cols = None
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        low = [clean(c).lower() for c in cells]
        if "company" in low:
            cols = {name: i for i, name in enumerate(low)}
            continue
        if cols is None or set(line.strip()) <= set("|-: "):
            continue

        def get(*names):
            for n in names:
                if n in cols and cols[n] < len(cells):
                    return cells[cols[n]]
            return ""

        company = clean(get("company"))
        if company in ("", "↳"):
            company = last
        last = company
        if "🔒" in line:
            continue
        url = href(get("application/link", "posting", "application", "link", "apply"))
        if not url:
            continue
        date_cell = clean(get("date posted", "age"))
        posted = month_day_to_date(date_cell) if re.match(r"[A-Za-z]{3} \d", date_cell) else age_to_date(date_cell)
        rows.append(row(company, clean(get("role", "position", "title")), clean(get("location")), url, source, posted,
                        clean(get("salary"))))
    return rows


def parse_simplify_readme(text):
    rows = []
    for m in re.finditer(r"^## [^\n]*(" + re.escape(settings.get("simplify_section")) + r")[^\n]*\n(.*?)(?=^## )", text,
                         flags=re.S | re.M):
        last = ""
        for tr in re.findall(r"<tr>(.*?)</tr>", m.group(2), flags=re.S):
            tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)
            if len(tds) < 5:
                continue
            company = clean(tds[0])
            if company in ("", "↳"):
                company = last
            last = company
            url = href(tds[3])
            if "🔒" in tr or not url:
                continue
            rows.append(row(company, clean(tds[1]), clean(tds[2]), url, "simplify", age_to_date(clean(tds[4]))))
    return rows


def parse_simplify(d):
    f = os.path.join(d, ".github", "scripts", "listings.json")
    if not os.path.exists(f):
        return parse_simplify_readme(open(os.path.join(d, "README.md"), encoding="utf-8").read())
    rows = []
    for x in json.load(open(f, encoding="utf-8")):
        if not (x.get("active") and x.get("is_visible")):
            continue
        posted = datetime.date.fromtimestamp(x["date_posted"]).isoformat() if x.get("date_posted") else ""
        rows.append(row(x.get("company_name", ""), x.get("title", ""), "; ".join(x.get("locations") or []),
                        x.get("url", ""), "simplify", posted))
    return rows


def markdown_parser(name, file):
    return lambda d: parse_md_tables(open(os.path.join(d, file), encoding="utf-8").read(), name)


PARSERS = {s["name"]: parse_simplify if s["kind"] == "simplify" else markdown_parser(s["name"], s.get("file", "README.md")) for s in settings.get("sources")}


def sync(name, url):
    d = path("data", name)
    if os.path.isdir(os.path.join(d, ".git")):
        ok = subprocess.run(["git", "-C", d, "fetch", "-q", "--depth", "1", "origin"]).returncode == 0 and \
            subprocess.run(["git", "-C", d, "reset", "-q", "--hard", "FETCH_HEAD"]).returncode == 0
    else:
        ok = subprocess.run(["git", "clone", "-q", "--depth", "1", url, d]).returncode == 0
    if not ok:
        print(f"WARNING: could not update {name}; using the existing copy if any")
    return d


def loc_key(loc):
    cities = set()
    for part in loc.split(";"):
        c = norm(part.split(",")[0])
        cities.add(LOCATION_ALIASES.get(c, "remote" if c.startswith("remote") else c))
    return " ".join(sorted(cities))


def key(r):
    return norm(r["company"]), norm(r["title"]), loc_key(r["location"])


def resolve_short_links(rows):
    cache = load_json("data/redirects.json", {})
    for r in rows:
        u = r["url"]
        if "go.vansh.nyc" not in u:
            continue
        if u not in cache:
            try:
                cache[u] = requests.head(u, allow_redirects=False, timeout=10).headers.get("location") or u
            except requests.RequestException:
                continue
        r["url"] = cache[u]
    save_json("data/redirects.json", cache)


def merge(rows):
    by_url, by_key, out = {}, {}, []
    for r in rows:
        u, k = norm_url(r["url"]), key(r)
        m = by_url.get(u) or by_key.get(k)
        if m:
            m["sources"].add(r["source"])
            m["pay_range"] = m["pay_range"] or r["pay_range"]
            m["posted_date"] = m["posted_date"] or r["posted_date"]
        else:
            m = dict(r, sources={r["source"]})
            out.append(m)
        by_url[u], by_key[k] = m, m
    return out


def merge_roles(old, merged, now, day, failed=()):
    old_by_url = {norm_url(r["url"]): r for r in old}
    old_by_key = {key(r): r for r in old}
    out, seen, new = [], set(), []
    for r in merged:
        prev = old_by_url.get(norm_url(r["url"])) or old_by_key.get(key(r))
        status = "new" if not prev else ("open" if prev["status"] in ("new", "closed") else prev["status"])
        page_closed = bool(prev) and prev["status"] == "closed" and prev.get("closed_reason") and not prev["closed_reason"].startswith("missing")
        check = {k: prev.get(k, "") for k in ("last_checked", "closed_hits")} if prev else {}
        if page_closed:
            status = "closed"
            check.update(closed_date=prev.get("closed_date", ""), closed_reason=prev["closed_reason"])
        if prev:
            seen.add(id(prev))
        keep = {k: prev.get(k, "") for k in ("first_seen", "digest_date", "pay_range", "pay_low", "pay_high", "pay_basis", "pay_confidence", "pay_est")} if prev else {}
        posted = keep.get("pay_range") or r.get("pay_range", "")
        carry = {k: keep.get(k, "") for k in ("pay_low", "pay_high", "pay_basis", "pay_confidence", "pay_est")}
        if r.get("pay_range") and not keep.get("pay_range"):
            carry = {k: "" for k in carry}
        r = dict(r, sources=";".join(sorted(r["sources"])), tier=tier(r["company"]), status=status, first_seen=keep.get("first_seen") or now,
                 digest_date=keep.get("digest_date", ""), **{"closed_date": "", **check}, pay_range=posted, **carry)
        if status == "new":
            new.append(r)
        out.append(r)
    for r in old:
        if id(r) in seen:
            continue
        if r["status"] not in USER_ROLE_STATUSES and "career page" not in r["sources"] and r["status"] != "closed" \
                and not r.get("missing_since") and not set(r["sources"].split(";")) & set(failed):
            r["missing_since"] = day.isoformat()
        out.append(r)
    return out, new


def run():
    raw = {}
    for name, url in SOURCES.items():
        d = sync(name, url)
        try:
            raw[name] = PARSERS[name](d)
        except (OSError, ValueError, KeyError) as e:
            print(f"WARNING: {name} failed to parse: {e}")
            raw[name] = []
        if not raw[name]:
            print(f"WARNING: {name} parsed to ZERO rows. Its format may have changed.")
    matched = {n: [r for r in rs if wanted_title(r["title"]) and us_location(r["location"])] for n, rs in raw.items()}
    _, sup_companies = suppressed()
    for n in matched:
        for r in matched[n]:
            m = re.search(r"ashbyhq\.com/([a-z0-9-]+)/", r["url"])
            if m and re.fullmatch(r"[0-9a-f]{8}( [0-9a-f]{4}){3} [0-9a-f]{12}", norm(r["company"])):
                r["company"] = m.group(1).replace("-", " ").title()
        matched[n] = [r for r in matched[n] if not company_suppressed(r["company"], sup_companies)]
    resolve_short_links(matched.get("vanshb03", []))
    merged = merge([r for rs in matched.values() for r in rs])

    out, new = merge_roles(read_csv("roles.csv"), merged, datetime.datetime.now().isoformat(timespec="seconds"), today(),
                           [n for n in SOURCES if not raw[n]])
    try:
        import pay
        pay.refresh(out, fetch=True, limit=150)
    except Exception as e:
        print(f"Pay ladder failed for new roles (they keep pay: unknown until the next run): {e!r}")
    out.sort(key=lambda r: (r["tier"], r["company"].lower(), r["title"].lower()))
    write_csv("roles.csv", ROLE_COLS, out)

    s = state()
    s["last_roles_run"] = today().isoformat()
    save_state(s)

    print("\nRows per source (parsed -> matching your filters):")
    for n in SOURCES:
        print(f"  {n:12} {len(raw[n]):6} -> {len(matched[n])}")
    print(f"Matching roles after dedupe: {len(merged)}")
    print(f"New since last run: {len(new)} ({sum(r['tier'] == '1' for r in new)} tier 1)")
    print("Overlap (deduped roles by source):")
    for n in SOURCES:
        only = sum(1 for r in merged if r["sources"] == {n})
        total = sum(1 for r in merged if n in r["sources"])
        print(f"  {n:12} in {total:4}, unique to it {only:4}")
    print(f"  in 2+ sources: {sum(1 for r in merged if len(r['sources']) > 1)}")
    return new
