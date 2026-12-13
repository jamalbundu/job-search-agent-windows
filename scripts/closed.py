import datetime
import html
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from common import load_json, norm_url, path, save_json, today

PROBE = "data/closed_probe.json"
REQUESTS = "data/closed_requests.json"
RESULTS = "data/closed_results.json"
APPROVED = "data/closed_approved"
RECENT_DAYS, OLD_EVERY, CREDIT_CAP, MINUTES = 14, 3, 25, 20
BLOCKED_HOSTS = ("linkedin.", "jobright.")
GONE = re.compile(r"no longer accepting applications|(position|job|role|posting|requisition) (is |has been |was )?(now )?(closed|filled|expired|no longer (available|open|active|posted))|"
                  r"job (posting )?not found|(job|position|posting) (you are|you're|you were) (looking for|trying to view) (is|was|has|can|does|doesn)|applications are closed", re.I)
GENERIC = re.compile(r"^/?([a-z]{2}([-_][a-z]{2})?/?)?(careers?|jobs?|search|job-search|openings|positions|home|students)?/?(index\.html|results|search|all)?/?$", re.I)


def verdict(kind, why):
    return {"verdict": kind, "why": why}


def visible(page):
    page = re.sub(r"<(script|style|noscript|template)\b.*?</\1>", " ", page, flags=re.S | re.I)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def http():
    import requests
    local = threading.local()

    def get(url):
        if not hasattr(local, "s"):
            local.s = requests.Session()
            local.s.headers["User-Agent"] = "Mozilla/5.0 (compatible; job-search-closed-check)"
        try:
            r = local.s.get(url, timeout=15)
            return r.status_code, r.url, r.text[:2000000] if "boards-api" not in url and "posting-api" not in url else r.text
        except Exception as e:
            return 0, url, type(e).__name__
    return get


class Boards:
    def __init__(self, get):
        self.get, self.seen, self.lock = get, {}, threading.Lock()

    def load(self, url, ids):
        with self.lock:
            entry = self.seen.setdefault(url, {"lock": threading.Lock(), "ids": None, "done": False})
        with entry["lock"]:
            if not entry["done"]:
                code, _, text = self.get(url)
                try:
                    entry["ids"] = ids(json.loads(text)) if code == 200 else None
                except (ValueError, KeyError, TypeError, AttributeError):
                    entry["ids"] = None
                entry["done"] = True
        return entry["ids"]


def check_url(url, get, boards):
    if any(h in url for h in BLOCKED_HOSTS):
        return verdict("skip", "site never read")
    m = re.search(r"//(?:boards|job-boards)\.greenhouse\.io/([\w-]+)/jobs/(\d+)", url)
    if m:
        api = f"https://boards-api.greenhouse.io/v1/boards/{m.group(1)}/jobs"
        ids = boards.load(api, lambda d: {str(j["id"]) for j in d["jobs"]})
        if ids is not None:
            if m.group(2) in ids:
                return verdict("open", "on the Greenhouse board")
            code = get(f"{api}/{m.group(2)}")[0]
            return (verdict("closed", "Greenhouse: job removed (404)") if code in (404, 410) else
                    verdict("open", "Greenhouse job still live") if code == 200 else verdict("error", f"Greenhouse HTTP {code}"))
    m = re.search(r"//jobs\.ashbyhq\.com/([^/?#]+)/([0-9a-f-]{36})", url)
    if m:
        ids = boards.load(f"https://api.ashbyhq.com/posting-api/job-board/{m.group(1)}", lambda d: {j["id"] for j in d["jobs"]})
        if ids:
            return verdict("open", "on the Ashby board") if m.group(2) in ids else verdict("weak", "not on the company's Ashby board")
        return verdict("error", "Ashby board not readable")
    m = re.search(r"//jobs\.lever\.co/([^/?#]+)/([0-9a-f-]{36})", url)
    if m:
        code = get(f"https://api.lever.co/v0/postings/{m.group(1)}/{m.group(2)}")[0]
        if code in (200, 404, 410):
            return verdict("open", "Lever posting live") if code == 200 else verdict("closed", f"Lever: posting removed ({code})")
        return verdict("error", f"Lever HTTP {code}")
    m = re.match(r"https://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)/job/([^?#]+?)(?:/apply[^?#]*)?/?(?:[?#].*)?$", url)
    if m:
        code, _, text = get(f"https://{m.group(1)}.{m.group(2)}.myworkdayjobs.com/wday/cxs/{m.group(1)}/{m.group(3)}/job/{m.group(4)}")
        if code == 200:
            try:
                info = json.loads(text)["jobPostingInfo"]
                return verdict("weak", "Workday: cannot apply any more") if info.get("canApply") is False else verdict("open", "Workday posting live")
            except (ValueError, KeyError, TypeError):
                return verdict("error", "Workday answer unreadable")
        return verdict("weak", f"Workday: posting not found ({code})") if code in (404, 410) else verdict("error", f"Workday HTTP {code}")
    code, final, page = get(url)
    if code in (404, 410):
        return verdict("closed", f"link returns {code}")
    if code in (401, 403, 406, 429):
        return verdict("ambiguous", f"site refused the check ({code})")
    if code != 200:
        return verdict("error", f"HTTP {code}" if code else f"no answer ({page})")
    if re.search(r'"@type"\s*:\s*"JobPosting"', page):
        return verdict("open", "page still carries the job posting data")
    a, b = urlparse(url), urlparse(final)
    if norm_url(url) != norm_url(final) and len(a.path.strip("/")) > 6 and GENERIC.match(b.path) and not re.search(r"\d{4,}", b.query + b.fragment):
        return verdict("weak", "redirects to a general careers page")
    text = visible(page)
    hit = GONE.search(text)
    if hit:
        return verdict("weak", f'page says "{hit.group(0)[:60]}"')
    if len(text) < 400:
        return verdict("ambiguous", "page has no readable text")
    return verdict("ok", "page loads, nothing says closed")


def inactive_urls(root=None):
    f = os.path.join(root or path("data", "simplify"), ".github", "scripts", "listings.json")
    try:
        rows = json.load(open(f, encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    live = {norm_url(x.get("url", "")) for x in rows if x.get("active") and x.get("is_visible")}
    return {norm_url(x.get("url", "")) for x in rows if x.get("active") is False} - live


def due(r, last, day):
    if r["status"] in ("applied", "skipped") or not r.get("url"):
        return False
    if not last:
        return True
    age = (day - datetime.date.fromisoformat(last[:10])).days
    try:
        recent = (day - datetime.date.fromisoformat(r.get("first_seen", "")[:10])).days <= RECENT_DAYS
    except ValueError:
        recent = True
    return age >= (1 if recent and r["status"] != "closed" else OLD_EVERY)


def probe(roles, day=None, get=None, minutes=MINUTES, workers=8, inactive=None):
    from vault import role_id
    day = day or today()
    get, saved = get or http(), load_json(PROBE, {})
    boards, inactive = Boards(get), inactive_urls() if inactive is None else inactive
    last = lambda r: (saved.get(role_id(r["url"])) or {}).get("date") or r.get("last_checked") or ""
    todo = [r for r in roles if r.get("url") and due(r, last(r), day)]
    todo.sort(key=lambda r: (last(r), r["status"] == "closed", r.get("tier") != "1"))
    stop, lock, done = time.time() + minutes * 60, threading.Lock(), [0]

    def one(r):
        if time.time() > stop:
            return
        if norm_url(r["url"]) in inactive and r.get("sources") == "simplify":
            v = verdict("closed", "marked inactive in the Simplify list")
        else:
            try:
                v = check_url(r["url"], get, boards)
            except Exception as e:
                v = verdict("error", type(e).__name__)
        with lock:
            fc = (saved.get(role_id(r["url"])) or {}).get("fc", "")
            saved[role_id(r["url"])] = dict(v, date=day.isoformat(), host=urlparse(r["url"]).netloc, fc=fc)
            done[0] += 1
            if done[0] % 100 == 0:
                save_json(PROBE, saved)
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, todo))
    save_json(PROBE, saved)
    return len(todo), done[0]


def held_hosts(saved, day):
    by = {}
    for v in saved.values():
        if v["date"] == day.isoformat() and v["verdict"] != "skip" and v["why"] != "marked inactive in the Simplify list":
            by.setdefault(v["host"], []).append(v["verdict"] in ("closed", "weak"))
    return {h for h, xs in by.items() if len(xs) >= 8 and sum(xs) / len(xs) >= 0.9}


def apply(roles, saved, day, approved):
    from vault import role_id
    held = held_hosts(saved, day)
    res = {"closed": [], "preview": [], "restored": [], "held": sorted(held), "checked": 0}
    for r in roles:
        if r["status"] in ("applied", "skipped") or not r.get("url"):
            continue
        v = saved.get(role_id(r["url"])) or {}
        kind = v.get("verdict", "")
        res["checked"] += v.get("date") == day.isoformat()
        if v.get("date", "") > (r.get("last_checked") or ""):
            r["last_checked"] = v["date"]
            hits = int(r.get("closed_hits") or 0)
            if kind in ("open", "ok"):
                hits = 0
            elif kind in ("closed", "weak") and v.get("host") not in held:
                hits = 2 if kind == "closed" else hits + 1
            r["closed_hits"] = str(min(hits, 2)) if hits else ""
        hits = int(r.get("closed_hits") or 0)
        if r["status"] == "closed":
            if kind == "open" and not hits:
                if approved:
                    r.update(status="open", closed_date="", closed_reason="", missing_since="")
                res["restored"].append(r)
            continue
        missing = (day - datetime.date.fromisoformat(r["missing_since"][:10])).days if r.get("missing_since") else 0
        why = (r.get("closed_reason") or v.get("why", "")) if hits >= 2 else (
            f"missing from its source lists since {r['missing_since']}" if missing >= 1 and kind not in ("open", "ok") else "")
        if not why:
            continue
        if approved:
            r.update(status="closed", closed_date=day.isoformat(), closed_reason=why)
            res["closed"].append(r)
        else:
            res["preview"].append((r, why))
    return res


def queued_for(gone, queue, contacts):
    from vault import norm_company, norm_title
    by = {c["email"].strip().lower(): c for c in contacts}
    urls = {norm_url(r["url"]) for r in gone}
    titles = {(norm_company(r["company"]), norm_title(r["title"])) for r in gone}
    out = []
    for q in queue:
        c = by.get(q["to"].strip().lower(), {})
        hit = (c.get("role_url") and norm_url(c["role_url"]) in urls) or (
            c.get("role_title") and (norm_company(q["company"]), norm_title(c["role_title"])) in titles)
        if q["status"] in ("pending", "sending") and hit:
            out.append(f"- {q['to']} ({q['company']}, {q['kind']}) {q['send_at'][:16].replace('T', ' ')} | role: {c.get('role_title', '')}")
    return out


def line(r, why):
    return f"- {r['company']}: {' '.join(r['title'].split())} | {why} | {r['url']}"


def credits_used(s, day):
    rec = s.get("closed_firecrawl") or {}
    return rec.get("used", 0) if rec.get("date") == day.isoformat() else 0


def ingest(saved, s, day):
    res = load_json(RESULTS, None)
    if res is None:
        return
    from outreach import archive
    asked = {x["id"] for x in load_json(REQUESTS, [])}
    for x in res.get("results", []):
        if x.get("id") in asked and x["id"] in saved and x.get("verdict") in ("open", "closed", "unclear") and x.get("evidence"):
            kind = {"open": "open", "closed": "weak", "unclear": "unclear"}[x["verdict"]]
            saved[x["id"]].update(verdict=kind, why=f"Firecrawl: {x['evidence'][:80]}", date=day.isoformat(), fc=day.isoformat())
    s["closed_firecrawl"] = {"date": day.isoformat(), "used": credits_used(s, day) + int(res.get("credits", 0))}
    archive(RESULTS)


def request(roles, saved, s, day):
    from vault import role_id
    left = max(0, CREDIT_CAP - credits_used(s, day))
    amb = [r for r in roles if r["status"] in ("new", "open") and r.get("url") and (saved.get(role_id(r["url"])) or {}).get("verdict") == "ambiguous"]
    amb.sort(key=lambda r: (saved[role_id(r["url"])].get("fc", ""), r.get("tier") != "1"))
    save_json(REQUESTS, [{"id": role_id(r["url"]), "company": r["company"], "title": r["title"], "url": r["url"]} for r in amb[:left]])
    return len(amb), min(left, len(amb))


def run(day=None):
    import vault
    from common import ROLE_COLS, read_csv, save_state, state, write_csv
    day, s = day or today(), state()
    roles, saved = read_csv("roles.csv"), load_json(PROBE, {})
    ingest(saved, s, day)
    save_json(PROBE, saved)
    approved = os.path.exists(path(APPROVED))
    res = apply(roles, saved, day, approved)
    amb, asked = request(roles, saved, s, day)
    write_csv("roles.csv", ROLE_COLS, roles)
    save_state(s)
    done = [r for r in roles if r["status"] == "closed" and r.get("closed_date") == day.isoformat() and r.get("closed_reason")]
    if approved:
        out = [f"Checked today: {res['checked']}. Archived today: {len(done)}. Restored: {len(res['restored'])}."]
        out += [line(r, r["closed_reason"]) for r in done] + [line(r, "restored, open again") for r in res["restored"]]
    else:
        out = [f"Checked today: {res['checked']}. PREVIEW ONLY, nothing archived until you create the empty file data/closed_approved: would archive {len(res['preview'])}, would restore {len(res['restored'])}."]
        out += [line(r, why) for r, why in res["preview"]] + [line(r, "would be restored") for r in res["restored"]]
    if res["held"]:
        out.append("Held because nearly every role on the site looked closed at once: " + ", ".join(res["held"]))
    if amb > asked:
        out.append(f"Firecrawl cap: {credits_used(s, day)} of {CREDIT_CAP} credits used; {amb} unclear pages, {amb - asked} left for a later run.")
    queued = queued_for(done if approved else [r for r, _ in res["preview"]], read_csv("data/send_queue.csv"), read_csv("recruiters.csv"))
    note = vault.run_note()
    vault.set_section(note, "Closed roles", out)
    if queued:
        vault.set_section(note, "Closed roles with queued emails", ["Nothing was cancelled. Delete a draft to cancel its send."] + queued)
    else:
        vault.remove_section(note, "Closed roles with queued emails")
    print(f"Closed-role check: {res['checked']} checked today, {len(res['closed'])} archived, {len(res['preview'])} in preview, {len(res['restored'])} "
          f"{'restored' if approved else 'would be restored'}, {len(res['held'])} sites held, {amb} unclear, {asked} Firecrawl requests, {len(queued)} queued emails affected")
    return dict(res, queued=queued, ambiguous=amb)


if __name__ == "__main__":
    from common import read_csv
    print("probe: due %d, checked %d" % probe(read_csv("roles.csv"), minutes=float(sys.argv[1]) if len(sys.argv) > 1 else MINUTES))
