import datetime
import glob
import html
import json
import os
import re
import statistics

import settings

from common import load_json, norm, norm_url, path, same_company, save_json, today

ESTIMATE_MAX_AGE_DAYS = 90
HOURS = 2080
FLOOR, CEIL = settings.get("pay_floor"), settings.get("pay_ceiling")
BASES = ("posted", "page", "company-peers", "dol-lca", "model")
PAY_COLS = ["pay_low", "pay_high", "pay_basis", "pay_confidence", "pay_est"]
PAGES = "data/pay_pages.json"
MODEL = "data/pay_model.json"
MODEL_REQUESTS = "data/pay_model_requests.json"
MODEL_RESULTS = "data/pay_model_results.json"
LCA_CACHE = "data/lca_wages.json"
REVIEW = "data/pay_review.json"
PAGE_LIMIT = 300
MODEL_LIMIT = 80
BLOCKED_HOSTS = ("linkedin.", "jobright.")
STATES = {"alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA", "colorado": "CO", "connecticut": "CT", "delaware": "DE",
          "district of columbia": "DC", "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID", "illinois": "IL", "indiana": "IN", "iowa": "IA",
          "kansas": "KS", "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
          "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ",
          "new mexico": "NM", "new york": "NY", "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR",
          "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC", "south dakota": "SD", "tennessee": "TN", "texas": "TX", "utah": "UT",
          "vermont": "VT", "virginia": "VA", "washington": "WA", "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY"}
ABBRS = set(STATES.values())
AMOUNT = re.compile(r"\$\s*(\d[\d,]*(?:\.\d+)?)\s*([kK])?")
BARE = re.compile(r"(?<![\w.])(\d{2,3}(?:,\d{3})+|\d{2,3}(?:\.\d+)?\s*[kK]|\d{2,3}\.\d{2})(?![\w])")
RANGE = re.compile(r"\$\s*\d[\d,]*(?:\.\d+)?\s*[kK]?(?:\s*(?:USD|per year|/yr|/year|annually|per hour|an hour|/hour|/hr|hourly))?"
                   r"\s*(?:-|–|—|to)\s*(?:USD\s*)?\$?\s*\d[\d,]*(?:\.\d+)?\s*[kK]?(?:[^.;\n<]{0,30})")
PAY_WORDS = re.compile(r"salary|pay range|base pay|compensation|pay rate|hourly rate|wage|pay scale|annual pay", re.I)


def level(title):
    return "intern" if re.search(r"\bintern", title, re.I) else "new grad"


def key(r):
    return f"{r['company'].strip().lower()}|{level(r['title'])}"


def model_key(r):
    return f"{norm(r['company'])}|{norm(r['title'])}|{norm(r.get('location', ''))}"


def parse_pay(text):
    if not text or not re.search(r"\d", text):
        return None
    t = str(text).replace("–", "-").replace("—", "-")
    vals = [float(a.replace(",", "")) * (1000 if k else 1) for a, k in AMOUNT.findall(t)]
    if not vals:
        vals = [float(re.sub(r"[,kK\s]", "", x)) * (1000 if x.strip()[-1] in "kK" else 1) for x in BARE.findall(t)]
    vals = [v for v in vals if v > 0]
    if not vals:
        return None
    if max(vals) < 1000 and (re.search(r"hour|/\s*hr\b|\bhr\b|hourly", t, re.I) or max(vals) < 300):
        vals = [v * HOURS for v in vals]
    elif max(vals) < 40000 and re.search(r"\bmonth|/\s*mo\b", t, re.I):
        vals = [v * 12 for v in vals]
    return int(round(min(vals))), int(round(max(vals)))


def sanity(lo, hi, est=True):
    if lo is None or hi is None or lo <= 0 or hi < lo or hi > 3 * lo:
        return None
    flag = lo < FLOOR or hi > CEIL
    if est:
        lo, hi = min(max(lo, FLOOR), CEIL), min(max(hi, FLOOR), CEIL)
        lo, hi = int(round(lo / 1000.0)) * 1000, int(round(hi / 1000.0)) * 1000
    return lo, hi, flag


def fields(lo, hi, basis, confidence, est):
    return {"pay_low": str(lo), "pay_high": str(hi), "pay_basis": basis, "pay_confidence": confidence, "pay_est": "true" if est else "false"}


def display(r):
    try:
        lo, hi = int(r.get("pay_low") or 0), int(r.get("pay_high") or 0)
    except ValueError:
        lo = hi = 0
    if not lo:
        p = parse_pay(r.get("pay_range", ""))
        s = sanity(p[0], p[1], False) if p else None
        if not s:
            return "pay: unknown"
        lo, hi = s[0], s[1]
        return f"${lo:,}" if lo == hi else f"${lo:,} - ${hi:,}"
    if str(r.get("pay_est")) == "true":
        return f"~${lo // 1000}k - ${hi // 1000}k (est.)"
    return f"${lo:,}" if lo == hi else f"${lo:,} - ${hi:,}"


def state_of(loc):
    loc = loc or ""
    for m in re.finditer(r"(?:,|\b)\s*([A-Z]{2})\b", loc):
        if m.group(1) in ABBRS:
            return m.group(1)
    low = loc.lower()
    for name, ab in sorted(STATES.items(), key=lambda kv: -len(kv[0])):
        if name in low:
            return ab
    return "remote" if "remote" in low else ""


def text_pay(text):
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text or "")))
    for m in PAY_WORDS.finditer(text):
        r = RANGE.search(text[m.start():m.start() + 400])
        if r and parse_pay(r.group(0)):
            return r.group(0).strip()
    return ""


def money(lo, hi, unit=""):
    hourly = "hour" in (unit or "").lower()
    fmt = (lambda v: f"${v:,.2f}") if hourly else (lambda v: f"${v:,.0f}")
    s = fmt(lo) if not hi or lo == hi else f"{fmt(lo)} - {fmt(hi)}"
    return s + (" per hour" if hourly else "")


def json_ld_pay(page):
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        for d in data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []:
            sal = d.get("baseSalary") if isinstance(d, dict) else None
            if isinstance(sal, dict):
                v = sal.get("value", sal)
                if isinstance(v, dict) and (v.get("minValue") or v.get("value")):
                    lo = float(v.get("minValue") or v.get("value"))
                    hi = float(v.get("maxValue") or lo)
                    return money(lo, hi, v.get("unitText", ""))
    return ""


def fetch_pay(url, get, boards=None):
    miss = []

    def g(u, as_json):
        d = get(u, as_json)
        if d is None:
            miss.append(u)
        return d
    pay, src = read_pay(url, g, boards if boards is not None else {})
    return pay, src + (" (unavailable)" if miss and not pay else "")


def read_pay(url, get, boards):
    if any(h in url for h in BLOCKED_HOSTS):
        return "", "skipped (blocked host)"
    m = re.search(r"greenhouse\.io/([\w-]+)/jobs/(\d+)", url)
    if m:
        d = get(f"https://boards-api.greenhouse.io/v1/boards/{m.group(1)}/jobs/{m.group(2)}?pay_transparency=true", True)
        for p in (d or {}).get("pay_input_ranges") or []:
            if p.get("min_cents"):
                return money(p["min_cents"] / 100, (p.get("max_cents") or p["min_cents"]) / 100, p.get("title", "")), "greenhouse api"
        return text_pay((d or {}).get("content", "")), "greenhouse api"
    m = re.search(r"jobs\.ashbyhq\.com/([^/?#]+)/([0-9a-f-]{36})", url)
    if m:
        org = m.group(1)
        if not boards.get(org):
            boards[org] = get(f"https://api.ashbyhq.com/posting-api/job-board/{org}?includeCompensation=true", True) or {}
        job = next((j for j in boards[org].get("jobs", []) if j.get("id") == m.group(2)), None)
        if not job:
            return "", "ashby api (not listed)"
        for c in ((job.get("compensation") or {}).get("summaryComponents") or []):
            if c.get("compensationType") == "Salary" and c.get("minValue"):
                return money(c["minValue"], c.get("maxValue") or c["minValue"], "hour" if "HOUR" in str(c.get("interval", "")).upper() else ""), "ashby api"
        return (job.get("compensation") or {}).get("compensationTierSummary") or text_pay(job.get("descriptionPlain", "")), "ashby api"
    m = re.search(r"jobs\.lever\.co/([^/?#]+)/([0-9a-f-]{36})", url)
    if m:
        d = get(f"https://api.lever.co/v0/postings/{m.group(1)}/{m.group(2)}", True) or {}
        sr = d.get("salaryRange") or {}
        if sr.get("min"):
            return money(sr["min"], sr.get("max") or sr["min"], "hour" if "hour" in str(sr.get("interval", "")) else ""), "lever api"
        return text_pay(" ".join([d.get("descriptionPlain", ""), d.get("additionalPlain", "")] + [x.get("content", "") for x in d.get("lists", [])])), "lever api"
    m = re.match(r"https://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)/job/(.+?)(?:/apply.*)?$", url)
    if m:
        d = get(f"https://{m.group(1)}.{m.group(2)}.myworkdayjobs.com/wday/cxs/{m.group(1)}/{m.group(3)}/job/{m.group(4)}", True) or {}
        return text_pay((d.get("jobPostingInfo") or {}).get("jobDescription", "")), "workday api"
    page = get(url, False) or ""
    return (json_ld_pay(page) or text_pay(page)), "posting page"


def http_get():
    import requests
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0 (compatible; job-search-pay-check)"

    def get(url, as_json):
        try:
            r = s.get(url, timeout=15)
            if r.status_code != 200:
                return None
            return r.json() if as_json else r.text
        except Exception:
            return None
    return get


def retry(e, day):
    return "unavailable" in e.get("source", "") and e.get("tries", 1) < 3 and e.get("date") != day


def fetch_pages(roles, limit=PAGE_LIMIT, get=None, workers=4):
    from concurrent.futures import ThreadPoolExecutor
    pages = load_json(PAGES, {})
    day = today().isoformat()
    todo = [r for r in roles if r.get("pay_basis") not in ("posted", "page") and not r.get("pay_range")
            and (norm_url(r["url"]) not in pages or retry(pages[norm_url(r["url"])], day))][:limit]
    get = get or http_get()
    boards = {}

    def one(r):
        try:
            return r, fetch_pay(r["url"], get, boards)
        except Exception as e:
            return r, ("", f"error {type(e).__name__}")
    with ThreadPoolExecutor(workers) as ex:
        for r, (pay, src) in ex.map(one, todo):
            pages[norm_url(r["url"])] = {"pay": pay, "source": src, "date": day, "tries": pages.get(norm_url(r["url"]), {}).get("tries", 0) + 1}
    save_json(PAGES, pages)
    return len(todo), sum(1 for r in todo if pages[norm_url(r["url"])]["pay"])


def peers(r, priced):
    st = state_of(r.get("location", ""))
    mine = [p for p in priced if p is not r and same_company(p["company"], r["company"]) and level(p["title"]) == level(r["title"])]
    same = [p for p in mine if st and state_of(p.get("location", "")) == st]
    for group, conf in ((same, "medium"), (mine, "low")):
        if len(group) >= 2:
            return int(statistics.median(int(p["pay_low"]) for p in group)), int(statistics.median(int(p["pay_high"]) for p in group)), conf
    return None


EMPLOYER_SUFFIX = re.compile(r"\b(inc|llc|l l c|corp|corporation|co|company|ltd|lp|llp|plc|the|usa|us|na|n a|holdings|group)\b")


def employer_key(name):
    return re.sub(r"\s+", " ", EMPLOYER_SUFFIX.sub(" ", norm(name))).strip()


def aggregate_lca(rows):
    wages = {}
    for r in rows:
        if not str(r.get("CASE_STATUS", "")).lower().startswith("certified"):
            continue
        title = f"{r.get('JOB_TITLE', '')} {r.get('SOC_TITLE', '')}".lower()
        if not re.search(settings.get("lca_titles"), title):
            continue
        if str(r.get("PW_WAGE_LEVEL", "")).strip().upper() not in ("I", "1", "LEVEL I"):
            continue
        try:
            w = float(str(r.get("WAGE_RATE_OF_PAY_FROM") or r.get("PREVAILING_WAGE") or 0).replace(",", "").replace("$", ""))
        except ValueError:
            continue
        unit = str(r.get("WAGE_UNIT_OF_PAY", "Year")).lower()
        w *= HOURS if unit.startswith("hour") else 52 if unit.startswith("week") else 26 if unit.startswith("bi") else 12 if unit.startswith("month") else 1
        if w <= 0:
            continue
        emp = employer_key(r.get("EMPLOYER_NAME", ""))
        for k in (f"{emp}|{str(r.get('WORKSITE_STATE', '')).upper()}", f"{emp}|*"):
            wages.setdefault(k, []).append(w)
    out = {}
    for k, ws in wages.items():
        ws.sort()
        q = statistics.quantiles(ws, n=4) if len(ws) >= 2 else [ws[0], ws[0], ws[0]]
        out[k] = [len(ws), int(q[0]), int(q[2])]
    return out


def read_xlsx(fname, cols):
    import zipfile
    import xml.etree.ElementTree as ET
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    z = zipfile.ZipFile(fname)
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for _, el in ET.iterparse(z.open("xl/sharedStrings.xml")):
            if el.tag == ns + "si":
                shared.append("".join(t.text or "" for t in el.iter(ns + "t")))
                el.clear()
    sheet = sorted(n for n in z.namelist() if n.startswith("xl/worksheets/sheet"))[0]
    head = None
    for _, el in ET.iterparse(z.open(sheet)):
        if el.tag != ns + "row":
            continue
        vals = {}
        for c in el.iter(ns + "c"):
            col = re.sub(r"\d", "", c.get("r", ""))
            v = c.find(ns + "v")
            t = c.find(ns + "is")
            val = shared[int(v.text)] if c.get("t") == "s" and v is not None else (v.text if v is not None else "".join(x.text or "" for x in t.iter(ns + "t")) if t is not None else "")
            vals[col] = val
        el.clear()
        if head is None:
            head = {k: v for k, v in vals.items() if v in cols}
            continue
        yield {name: vals.get(col, "") for col, name in head.items()}


def lca_table():
    files = sorted(glob.glob(path("data", "LCA_Disclosure_Data_*.xlsx")))
    cache = load_json(LCA_CACHE, {})
    if not files:
        return cache.get("wages", {})
    src = os.path.basename(files[-1])
    if cache.get("source") != src:
        cols = {"CASE_STATUS", "EMPLOYER_NAME", "JOB_TITLE", "SOC_TITLE", "WORKSITE_STATE", "WAGE_RATE_OF_PAY_FROM", "WAGE_UNIT_OF_PAY",
                "PREVAILING_WAGE", "PW_WAGE_LEVEL"}
        cache = {"source": src, "built": today().isoformat(), "wages": aggregate_lca(read_xlsx(files[-1], cols))}
        save_json(LCA_CACHE, cache)
    return cache["wages"]


def lca(r, table, by_company):
    ck = norm(r["company"])
    if ck not in by_company:
        emp = employer_key(r["company"])
        names = {k.split("|")[0] for k in table}
        by_company[ck] = emp if emp in names else next((n for n in sorted(names) if emp and n.startswith(emp + " ")), "")
    emp = by_company[ck]
    if not emp:
        return None
    st = state_of(r.get("location", ""))
    for k in (f"{emp}|{st}", f"{emp}|*"):
        if k in table and table[k][0] >= 3:
            n, lo, hi = table[k]
            return lo, hi, "medium" if n >= 5 else "low"
    return None


def model_cached(r, model, old):
    e = model.get(model_key(r))
    if e:
        return e["low"], e["high"], e.get("confidence", "low")
    o = old.get(key(r))
    if o and o.get("low") and o.get("high") and not o.get("unknown"):
        return o["low"] * 1000, o["high"] * 1000, "medium" if o.get("sources") else "low"
    return None


def price(roles, pay=None, pages=None, model=None, table=None, review=None):
    pay = pay if pay is not None else load_json("data/pay.json", {})
    pages = pages if pages is not None else load_json(PAGES, {})
    model = model if model is not None else load_json(MODEL, {})
    table = table if table is not None else lca_table()
    review = review if review is not None else []
    posted_pay = pay.get("posted", {})

    def set_from(r, lo, hi, basis, conf, est):
        s = sanity(lo, hi, est)
        if not s:
            return False
        if s[2]:
            review.append({"company": r["company"], "title": r["title"], "url": r["url"], "basis": basis, "raw": [lo, hi]})
        r.update(fields(s[0], s[1], basis, conf, est))
        return True
    for r in roles:
        posted = r.get("pay_range") or posted_pay.get(r["url"], {}).get("pay", "")
        if posted and r.get("pay_basis") not in ("posted", "page"):
            r.update({c: "" for c in PAY_COLS})
        pg = pages.get(norm_url(r["url"]), {})
        if pg.get("pay") and r.get("pay_basis") not in ("posted", "page"):
            r.update({c: "" for c in PAY_COLS})
        if posted and not r.get("pay_basis"):
            p = parse_pay(posted)
            if p and set_from(r, p[0], p[1], "page" if posted == pg.get("pay") else "posted", "high", False):
                continue
        if not r.get("pay_basis") and pg.get("pay"):
            p = parse_pay(pg["pay"])
            if p and set_from(r, p[0], p[1], "page", "high", False):
                r["pay_range"] = r.get("pay_range") or pg["pay"]
    priced = [r for r in roles if r.get("pay_basis") in ("posted", "page")]
    by_company, need = {}, []
    for r in roles:
        if r.get("pay_basis"):
            continue
        p = peers(r, priced)
        if p and set_from(r, p[0], p[1], "company-peers", p[2], True):
            continue
        p = lca(r, table, by_company) if table else None
        if p and set_from(r, p[0], p[1], "dol-lca", p[2], True):
            continue
        p = model_cached(r, model, pay.get("estimates", {}))
        if p and set_from(r, p[0], p[1], "model", p[2], True):
            continue
        need.append(r)
    return need, review


def ingest_model(res, model=None):
    model = model if model is not None else load_json(MODEL, {})
    bad = []
    for e in res if isinstance(res, list) else res.get("estimates", []):
        k = e.get("key", "")
        lo, hi = e.get("low"), e.get("high")
        if k.count("|") != 2 or not isinstance(lo, int) or not isinstance(hi, int) or hi <= lo or not e.get("basis"):
            bad.append(f"{k or '?'}: needs key company|title|location, integer low < high (annual USD) and a one-line basis")
            continue
        if not sanity(lo, hi):
            bad.append(f"{k}: range {lo}-{hi} fails the sanity check (high over 3x low)")
            continue
        conf = e.get("confidence", "low")
        conf = conf if conf in ("low", "medium") and (conf == "low" or e.get("sources")) else "low"
        model[k] = {"low": lo, "high": hi, "basis": e["basis"], "confidence": conf, "sources": e.get("sources", []), "date": today().isoformat()}
    return model, bad


def model_requests(need, limit=MODEL_LIMIT):
    out, seen = [], set()
    for r in need:
        k = model_key(r)
        if k in seen:
            continue
        seen.add(k)
        out.append({"key": k, "company": r["company"], "title": r["title"], "location": r["location"], "level": level(r["title"]),
                    "known": {"tier": r.get("tier", ""), "posted_date": r.get("posted_date", "")}})
    return out[:limit], len(out)


def merge(pay, res):
    day = today().isoformat()
    bad = []
    for p in res.get("posted", []):
        if not p.get("url") or (p.get("pay") and not re.search(r"\d", p["pay"])) or (p.get("pay") and not p.get("source")):
            bad.append(f"posted {p.get('url', '?')}: needs url, and pay with a number plus source")
            continue
        pay["posted"][p["url"]] = {"pay": p.get("pay", "").strip(), "source": p.get("source", ""), "date": day}
    return bad


def counts(roles):
    import collections
    c = collections.Counter((r.get("pay_basis") or "none", r.get("pay_confidence") or "-") for r in roles)
    return c


def refresh(roles, fetch=True, limit=PAGE_LIMIT, get=None):
    from outreach import archive
    pay = load_json("data/pay.json", {})
    pay.setdefault("posted", {})
    res = load_json("data/pay_results.json", None)
    if res is not None:
        for b in merge(pay, res):
            print(f"PAY RESULT REJECTED: {b}")
        save_json("data/pay.json", pay)
        archive("data/pay_results.json")
    model = load_json(MODEL, {})
    res = load_json(MODEL_RESULTS, None)
    if res is not None:
        model, bad = ingest_model(res, model)
        for b in bad:
            print(f"PAY ESTIMATE REJECTED: {b}")
        save_json(MODEL, model)
        archive(MODEL_RESULTS)
    fetched = found = 0
    if fetch:
        fetched, found = fetch_pages(roles, limit, get)
    need, review = price(roles, pay, None, model)
    req, total = model_requests(need)
    save_json(MODEL_REQUESTS, req)
    old = {x["url"]: x for x in load_json(REVIEW, [])}
    old.update({x["url"]: x for x in review})
    live = {r["url"] for r in roles if r.get("pay_basis")}
    review = [x for x in old.values() if x["url"] in live]
    save_json(REVIEW, review)
    return {"fetched": fetched, "found": found, "need_model": total, "requested": len(req), "review": len(review)}


def run(roles):
    from common import ROLE_COLS, write_csv
    r = refresh(roles)
    write_csv("roles.csv", ROLE_COLS, roles)
    c = counts(roles)
    print(f"Pay: fetched {r['fetched']} postings ({r['found']} with pay); {r['need_model']} roles still need a model estimate, "
          f"{r['requested']} written to {MODEL_REQUESTS}; {r['review']} ranges clamped for review in {REVIEW}")
    for (b, conf), n in sorted(c.items()):
        print(f"  {b:14} {conf:7} {n}")
    return r
