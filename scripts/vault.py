import datetime
import glob
import json
import os
import re

from common import (apollo_limit, daily_ceiling, FIRECRAWL_ALERT_SHARE, FIRECRAWL_MONTHLY_BUDGET, PAUSE_STATUSES, VAULT, pause_exempt,
                    COMPANY_OVERRIDES, apollo_spent_today, override_for, override_lines, read_csv, state, save_state, today, write_csv)

RESEARCH_DAYS = 14
WAITING = {"drafted", "followup_drafted"}
EMAILED = {"sent", "followup_sent", "replied", "bounced", "followup_drafted"}


def note(folder, name):
    import sync_graph
    return os.path.join(VAULT, folder, sync_graph.note_name(name) + ".md")


def split(text):
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end != -1:
            return text[4:end].split("\n"), text[end + 4:].lstrip("\n")
    return [], text


def scalar(v):
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    v = str(v)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}|-?\d+(\.\d+)?", v):
        return v
    return json.dumps(v, ensure_ascii=False)


def render(key, v):
    if isinstance(v, list):
        return [f"{key}:"] + [f"  - {scalar(x)}" for x in v] if v else [f"{key}: []"]
    return [f"{key}: {scalar(v)}".rstrip()]


def parse_value(raw):
    raw = raw.strip()
    if raw in ("", "null"):
        return ""
    if raw in ("true", "false"):
        return raw == "true"
    if raw == "[]":
        return []
    if raw[0] in "\"'":
        try:
            return json.loads(raw) if raw[0] == '"' else raw.strip("'")
        except ValueError:
            return raw.strip("\"'")
    return raw


def props(path):
    if not os.path.exists(path):
        return {}
    lines, _ = split(open(path, encoding="utf-8").read())
    out, key = {}, None
    for line in lines:
        m = re.match(r"^([A-Za-z_][\w-]*):(.*)$", line)
        if m:
            key = m.group(1)
            out[key] = parse_value(m.group(2))
        elif key and re.match(r"^\s+-\s", line):
            if not isinstance(out[key], list):
                out[key] = []
            out[key].append(parse_value(line.split("-", 1)[1]))
    return out


def set_props(path, updates, template=None):
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        base = open(os.path.join(VAULT, "Templates", template + ".md"), encoding="utf-8").read() if template else "---\n---\n"
        open(path, "w", encoding="utf-8").write(base)
        if template == "Company":
            updates = {"hub": "[[Dashboard]]", **updates}
    text = open(path, encoding="utf-8").read()
    lines, body = split(text)
    if not text.startswith("---\n"):
        body = text
    for key, v in updates.items():
        start = next((i for i, l in enumerate(lines) if re.match(rf"^{re.escape(key)}:", l)), None)
        if start is None:
            if v is not None:
                lines += render(key, v)
            continue
        end = start + 1
        while end < len(lines) and re.match(r"^\s+-\s", lines[end]):
            end += 1
        lines[start:end] = [] if v is None else render(key, v)
    tmp = path + ".tmp"
    open(tmp, "w", encoding="utf-8").write("---\n" + "\n".join(lines) + "\n---\n\n" + body)
    os.replace(tmp, path)


def set_section(path, heading, lines_out):
    text = open(path, encoding="utf-8").read()
    block = f"## {heading}\n\n" + ("\n".join(lines_out) + "\n" if lines_out else "")
    pat = re.compile(rf"^## {re.escape(heading)}\n.*?(?=^## (?!{re.escape(heading)}\n)|\Z)", re.S | re.M)
    text = pat.sub(lambda m: block + "\n", text, count=1) if pat.search(text) else text.rstrip("\n") + "\n\n" + block
    open(path, "w", encoding="utf-8").write(text)


def section_lines(path, heading):
    if not os.path.exists(path):
        return []
    m = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", open(path, encoding="utf-8").read(), re.S | re.M)
    return [l for l in (m.group(1).split("\n") if m else []) if l.strip()]


def stem(folder, name):
    return os.path.basename(note(folder, name))[:-3]


def ensure_note(folder, name, template):
    path = note(folder, name)
    if os.path.exists(path):
        return False
    set_props(path, {}, template)
    return True


def unlink(v):
    return re.sub(r"^\[\[(.*?)(\|.*)?\]\]$", r"\1", str(v or "").strip())


def link_contact(path, company):
    import sync_graph
    company = unlink(company)
    if not company:
        return None
    made = [f"Companies/{stem('Companies', company)}.md"] if ensure_note("Companies", company, "Company") else []
    text = open(path, encoding="utf-8").read()
    _, body = split(text)
    head = text[:len(text) - len(body)]
    new = head + sync_graph.unlink(sync_graph.strip_link_lines(body)).lstrip("\n")
    if new != text:
        tmp = path + ".tmp"
        open(tmp, "w", encoding="utf-8").write(new)
        os.replace(tmp, path)
    return made


def link_all():
    import sync_graph
    made, linked, unlinked = [], 0, []
    for f in sorted(glob.glob(os.path.join(VAULT, "Contacts", "*.md"))):
        p = props(f)
        if unlink(p.get("company")) and not str(p.get("company")).startswith("[["):
            set_props(f, {"company": f"[[{unlink(p.get('company'))}]]"})
        r = link_contact(f, p.get("company"))
        if r is None:
            unlinked.append(os.path.basename(f)[:-3])
            continue
        made += r
        linked += 1
    g = sync_graph.sync(VAULT)
    return {"contacts_linked": linked, "notes_created": made, "no_company": unlinked, "graph": g, "links": g.link_report()}


def run_note(day=None):
    day = day or today()
    path = note("Runs", day.isoformat())
    if not os.path.exists(path):
        set_props(path, {"date": day.isoformat()}, "Run")
    return path


def research_facts(company, day=None):
    path = note("Companies", company)
    when = str(props(path).get("research_date") or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", when):
        return []
    if ((day or today()) - datetime.date.fromisoformat(when)).days > RESEARCH_DAYS:
        return []
    out = []
    for l in section_lines(path, "Research"):
        m = re.match(r"^-\s+(.*?)\s*\(\[[^\]]*\]\((https?://[^)\s]+)\)\)\s*$", l)
        if m:
            out.append({"fact": m.group(1), "source": m.group(2)})
    return out


def firecrawl(s, add=0):
    month = today().strftime("%Y-%m")
    fc = s.get("firecrawl") or {}
    if fc.get("month") != month:
        fc = {"month": month, "used": 0}
    fc["used"] += add
    s["firecrawl"] = fc
    return fc


def research_mode(s):
    return "cache-only" if firecrawl(s)["used"] >= FIRECRAWL_ALERT_SHARE * FIRECRAWL_MONTHLY_BUDGET else "full"


def paused_companies():
    out = {}
    for a in read_csv("applications.csv"):
        if a["status"] in PAUSE_STATUSES and a.get("confirmed") == "yes" and not pause_exempt(a["company"]):
            out.setdefault(a["company"], f"{a['status']}: {a['role']}")
    return [f"{c} ({why})" for c, why in sorted(out.items())]


def no_outreach_names():
    p = props(note("Agent", "State"))
    names = [str(x) for x in (p.get("no_outreach") or [])] + [x.split(" (")[0] for x in paused_companies()]
    return [n.split(" | ")[0].strip() for n in names if n]


def queue_state(c, queue):
    import mailer
    mine = [r for r in queue if r["to"] == c["email"].strip().lower()]
    if not mine:
        return None, None
    last = max(mine, key=lambda r: r.get("queued_at") or "")
    when = mailer.local(last["send_at"]).strftime("%Y-%m-%d %H:%M") + f" from {last['account']}" if last["status"] == "pending" else None
    return when, f"{last['kind']}: {last['status']}" + (f" ({last['error']})" if last.get("error") and last["status"] != "sent" else "")


def contact_updates(c, cur, queue=()):
    reply = c["status"] == "replied" or bool(c.get("reply_date"))
    sent = (c.get("sent_date") or "")[:10]
    up = {"company": f"[[{c['company']}]]", "title": c.get("title", ""), "contact_type": c.get("contact_type", ""),
          "email": c["email"], "tier": c.get("outreach_tier", "") or c.get("tier", ""), "status": c["status"],
          "date_drafted": (c.get("drafted_at") or "")[:10], "date_emailed": sent or cur.get("date_emailed", ""),
          "reply_status": "replied" if reply else ("no reply" if sent else ""),
          "reply_due": reply and not c.get("reply_handled"),
          "followup_due": (datetime.date.fromisoformat(sent) + datetime.timedelta(days=7)).isoformat()
          if sent and not reply and c["status"] == "sent" else ""}
    if "send_queue" in cur:
        up["send_queue"] = None
    up["scheduled_send"], up["send_status"] = queue_state(c, queue)
    up["sent_from"] = c.get("sent_from") or (cur.get("sent_from") if sent else None)
    up["draft_account"] = c.get("draft_account", "") if c["status"] in WAITING else cur.get("draft_account", "")
    up["superseded"] = (f"outreach-account draft {c['superseded_draft_id']} superseded, send the applications-account version" if c.get("superseded_draft_id") else None)
    if c.get("affil_checked_date"):
        up.update({k: c.get(k, "") for k in ("affil_confidence", "affil_source_url", "affil_checked_date")})
        up["affil_org"] = c["affil_org"] if c.get("affil_org") and c.get("affil_confidence") == "verified" else ""
    return up


def sync_contacts(rows):
    n = 0
    try:
        import mailer
        queue = mailer.load_queue()
    except Exception:
        queue = []
    for c in rows:
        if c["status"] not in WAITING | EMAILED or not c.get("name"):
            continue
        path = note("Contacts", c["name"])
        set_props(path, contact_updates(c, props(path), queue), "Contact")
        link_contact(path, c["company"])
        n += 1
    return n


def sync_state(s, rows):
    day = today().isoformat()
    sent_today = sum(1 for c in rows if (c.get("sent_date") or "")[:10] == day or (c["status"] == "followup_sent" and c.get("last_contacted") == day))
    drafted_today = sum(1 for c in rows if (c.get("drafted_at") or "")[:10] == day)
    fc = firecrawl(s)
    nxt = s.get("base_cap_next") or {}
    up = {"date": day, "base_cap": s.get("base_cap", 10), "base_cap_next": f"{nxt.get('cap')} from {nxt.get('from')}" if nxt else "",
          "hard_ceiling": daily_ceiling(), "drafted_today": drafted_today, "sent_today": sent_today,
          "last_send_at": None, "send_halt": None,
          "sent_total": sum(1 for c in rows if c.get("sent_date")), "bounce_rate": round(float(s.get("bounce_rate") or 0) * 100, 1),
          "bounces": sum(1 for c in rows if c["status"] == "bounced"), "replies_total": sum(1 for c in rows if c["status"] == "replied" or c.get("reply_date")),
          "reply_rate": round(float(s.get("reply_rate") or 0) * 100, 1), "outreach_halt": s.get("halt", "") or "", "company_overrides": override_lines(),
          "apollo_spent_today": apollo_spent_today(s),
          "apollo_daily_limit": apollo_limit(), "firecrawl_month": fc["month"], "firecrawl_used": fc["used"],
          "firecrawl_budget": FIRECRAWL_MONTHLY_BUDGET, "firecrawl_alert": fc["used"] >= FIRECRAWL_ALERT_SHARE * FIRECRAWL_MONTHLY_BUDGET,
          "research_mode": research_mode(s), "paused_companies": paused_companies(),
          "missed_runs": [a["detail"] for a in s.get("missed_runs", []) if not a.get("shown")],
          "superseded_drafts": [f"{c['name']} ({c['company']}): outreach-account copy {c['superseded_draft_id']} superseded, send the applications-account version"
                                for c in rows if c.get("superseded_draft_id") and c["status"] in WAITING]}
    try:
        import brief
        import mailer
        import digest
        up.update(brief.state_props(brief.state_numbers(digest.season_applications(read_csv("applications.csv")), rows, mailer.load_queue(), s, today()), today()))
    except Exception as e:
        print(f"Your state numbers not written to State.md: {e!r}")
    set_props(note("Agent", "State"), up)


def write_full_digest(lines):
    import sync_graph
    set_section(run_note(), "Digest (full)", [sync_graph.unlink(l).replace("\n## ", "\n### ") if l.strip() else "" for l in lines])


def sync_run_note(rows):
    day = today().isoformat()
    path = run_note()
    drafted = [c for c in rows if (c.get("drafted_at") or "")[:10] == day]
    set_section(path, "Drafted", [f"- {c['name']}, {c.get('title', '')} at {c['company']} (tier {c.get('outreach_tier', '')}, {c['status']})" for c in drafted])
    set_props(path, {"drafted": len(drafted)})


def expire_overrides(s, day=None):
    d = (day or today()).isoformat()
    done = s.setdefault("overrides_expired", [])
    out = []
    for n, o in COMPANY_OVERRIDES.items():
        if d > o["until"] and n not in done:
            text = (f"{n} exception ended after {o['until']}: the override and its starred status were removed on {d}; "
                    f"normal {n} limits apply again (drafts already held stay held until you release them)")
            append_issue(text)
            remove_section(note("Companies", n), "Approved facts")
            if os.path.exists(note("Companies", n)):
                set_props(note("Companies", n), {"starred": False})
            done.append(n)
            out.append(text)
    return out


def remove_section(path, heading):
    if not os.path.exists(path):
        return
    text = open(path, encoding="utf-8").read()
    pat = re.compile(rf"^## {re.escape(heading)}[^\n]*\n.*?(?=^## |\Z)", re.S | re.M)
    open(path, "w", encoding="utf-8").write(pat.sub("", text).rstrip("\n") + "\n")


def write_override_facts():
    for n, o in COMPANY_OVERRIDES.items():
        if o.get("approved_facts") and override_for(n):
            path = note("Companies", n)
            if not os.path.exists(path):
                set_props(path, {"company": n}, "Company")
            set_section(path, "Approved facts", [f"Approved fact source for {n} only, {o['start']} to {o['until']}; removed automatically on the day after. "
                                                       "Use a different detail in each email."]
                        + [f"- {f}" for f in o["approved_facts"]])


def log_override_contact(c, group, why):
    path = run_note()
    head = f"{c['company']} outreach"
    lines = section_lines(path, head)
    line = f"- {c['name']}, {c.get('title', '')} ({group}): {why}"
    if line not in lines:
        set_section(path, head, lines + [line])


def sync():
    s = state()
    expire_overrides(s)
    write_override_facts()
    rows = read_csv("recruiters.csv")
    n = sync_contacts(rows)
    sync_state(s, rows)
    sync_run_note(rows)
    save_state(s)
    print(f"Vault synced: {n} contact notes, Agent/State.md, Runs/{today().isoformat()}.md")
    sync_roles()
    refresh_graph()


def refresh_graph(contacts=False):
    try:
        import sync_graph
        if contacts:
            sync_contacts(read_csv("recruiters.csv"))
        g = sync_graph.sync(VAULT)
        try:
            reconcile_if_apps_changed()
        except Exception as e:
            print(f"Role reconcile after the graph sync failed: {e!r}")
        print(f"Graph synced: created {g.counts['created']}, updated {g.counts['updated']}, unchanged {g.counts['unchanged']}, "
              f"removed applications {len(g.removed)}, graph.json {g.graph}, problems {len(g.problems)}")
        return g
    except Exception as e:
        import traceback
        from common import path
        os.makedirs(path("logs"), exist_ok=True)
        with open(path("logs", "sync_graph.log"), "a") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} FAILED: {e!r}\n{traceback.format_exc()}")
        print(f"Graph sync failed (logged to logs/sync_graph.log): {e!r}")
        return None


def append_issue(text):
    path = run_note()
    lines = section_lines(path, "Issues")
    set_section(path, "Issues", lines + [f"- {text}"])


def record_firecrawl(credits, company=""):
    s = state()
    fc = firecrawl(s, credits)
    if company:
        from common import override_name, override_spend
        override_spend(s, override_name(company) or company, "firecrawl", credits)
    save_state(s)
    rows = read_csv("recruiters.csv")
    sync_state(s, rows)
    share = fc["used"] / FIRECRAWL_MONTHLY_BUDGET if FIRECRAWL_MONTHLY_BUDGET else 0
    print(f"Firecrawl {fc['month']}: {fc['used']} of {FIRECRAWL_MONTHLY_BUDGET} credits ({share:.0%}); research mode: {research_mode(s)}")


def company_applications():
    rows = []
    for f in sorted(glob.glob(os.path.join(VAULT, "Companies", "*.md"))):
        company = os.path.basename(f)[:-3]
        stage = str(props(f).get("stage") or "")
        _, body = split(open(f, encoding="utf-8").read())
        for line in body.split("\n"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.startswith("|") else []
            if len(cells) < 3 or cells[0] in ("Role", "") or set(cells[0]) <= set("-: "):
                continue
            rows.append((company, cells[0], cells[1], cells[2], stage))
    return rows


VIEW_TYPES = {"table", "cards", "list", "map", "kanban"}
FILE_PROPS = {"name", "basename", "path", "folder", "ext", "size", "ctime", "mtime", "tags", "links", "backlinks", "embeds", "properties", "file"}
FUNCS = {"if", "date", "today", "now", "duration", "file", "link", "inFolder", "hasTag", "hasLink", "hasProperty", "contains", "toString",
         "round", "format", "matches", "lower", "upper", "length", "isEmpty", "startsWith", "endsWith", "min", "max", "number", "list", "join"}


def yaml_load(text):
    import yaml
    try:
        return json.loads(json.dumps(yaml.safe_load(text), default=str))
    except yaml.YAMLError as e:
        raise ValueError(str(e).split("\n")[0])


def note_keys():
    keys, scope = set(), {}
    for f in glob.glob(os.path.join(VAULT, "**", "*.md"), recursive=True):
        if "/.obsidian/" in f.replace(os.sep, "/"):
            continue
        ks = set(props(f))
        keys |= ks
        scope[os.path.relpath(f, VAULT)] = ks
    return keys, scope


def filter_strings(f):
    if isinstance(f, str):
        return [f]
    if isinstance(f, dict):
        return [s for v in f.values() for s in filter_strings(v)]
    if isinstance(f, list):
        return [s for v in f for s in filter_strings(v)]
    return []


def check_expr(expr, keys, formulas, where):
    out = []
    if expr.count("(") != expr.count(")"):
        out.append(f"{where}: unbalanced parentheses in {expr!r}")
    if expr.count('"') % 2:
        out.append(f"{where}: unbalanced double quotes in {expr!r}")
    bare = re.sub(r'"[^"]*"', '""', expr)
    for fn in re.findall(r"\.?([A-Za-z_]\w*)\(", bare):
        if fn not in FUNCS:
            out.append(f"{where}: unknown function {fn}() in {expr!r}")
    for m in re.finditer(r"(?<![\w.\"])(note\.|formula\.|file\.|this\.)?([A-Za-z_][\w-]*)(?![\w-])(?!\s*\()", bare):
        prefix, name = m.group(1) or "", m.group(2)
        if name in ("true", "false", "null", "and", "or", "not", "values") or prefix == "this.":
            continue
        if prefix == "file." and name not in FILE_PROPS:
            out.append(f"{where}: unknown file property file.{name}")
        elif prefix == "formula." and name not in formulas:
            out.append(f"{where}: formula.{name} is not defined")
        elif not prefix and keys and name not in keys and name not in ("file", "note", "formula", "days", "hours", "minutes", "year", "month", "day"):
            out.append(f"{where}: property {name!r} is not set in any note (column or filter will be empty)")
    return out


def check_base(spec, where, keys):
    out = []
    if not isinstance(spec, dict):
        return [f"{where}: not a YAML mapping"]
    extra = set(spec) - {"filters", "formulas", "properties", "summaries", "views"}
    if extra:
        out.append(f"{where}: unknown top-level keys {sorted(extra)}")
    formulas = spec.get("formulas") or {}
    for name, expr in formulas.items():
        out += check_expr(str(expr), keys, formulas, f"{where} formula {name}")
    for s in filter_strings(spec.get("filters")):
        out += check_expr(s, keys, formulas, f"{where} filter")
        for folder in re.findall(r'inFolder\("([^"]+)"\)', s):
            if not os.path.isdir(os.path.join(VAULT, folder)):
                out.append(f"{where}: folder {folder!r} does not exist")
        for p in re.findall(r'file\.path == "([^"]+)"', s):
            if not os.path.exists(os.path.join(VAULT, p)):
                out.append(f"{where}: file {p!r} does not exist")
    for k in (spec.get("properties") or {}):
        if not re.match(r"^(note|formula|file)\.", k):
            out.append(f"{where}: properties key {k!r} needs a note., formula. or file. prefix (displayName is ignored)")
    views = spec.get("views") or []
    if not views:
        out.append(f"{where}: no views")
    for i, v in enumerate(views):
        vw = f"{where} view {v.get('name') or i}"
        if v.get("type") not in VIEW_TYPES:
            out.append(f"{vw}: unknown type {v.get('type')!r}")
        if not v.get("name"):
            out.append(f"{vw}: no name")
        if v.get("type") == "kanban" and not (v.get("groupBy") or {}).get("property"):
            out.append(f"{vw}: kanban needs groupBy.property")
        if v.get("type") == "map":
            out.append(f"{vw}: map view needs the Maps plugin and lat/lng properties")
        g = v.get("groupBy") or {}
        if g and g.get("direction", "ASC") not in ("ASC", "DESC"):
            out.append(f"{vw}: groupBy direction must be ASC or DESC")
        for srt in v.get("sort") or []:
            if not isinstance(srt, dict) or srt.get("direction") not in ("ASC", "DESC"):
                out.append(f"{vw}: sort entries need property and direction ASC/DESC (silently ignored otherwise)")
        for s in filter_strings(v.get("filters")):
            out += check_expr(s, keys, formulas, f"{vw} filter")
        for col in (v.get("order") or []) + ([g["property"]] if g.get("property") else []) + [s.get("property", "") for s in v.get("sort") or [] if isinstance(s, dict)]:
            out += check_expr(str(col), keys, formulas, f"{vw} column")
    return out


def check_bases():
    keys, _ = note_keys()
    problems, checked = [], 0
    for f in sorted(glob.glob(os.path.join(VAULT, "**", "*.base"), recursive=True)):
        where = os.path.relpath(f, VAULT)
        checked += 1
        try:
            problems += check_base(yaml_load(open(f, encoding="utf-8").read()), where, keys)
        except ValueError as e:
            problems.append(f"{where}: YAML error: {e}")
    for f in sorted(glob.glob(os.path.join(VAULT, "**", "*.md"), recursive=True)):
        text = open(f, encoding="utf-8").read()
        rel = os.path.relpath(f, VAULT)
        for i, block in enumerate(re.findall(r"```base\n(.*?)```", text, re.S), 1):
            checked += 1
            try:
                problems += check_base(yaml_load(block), f"{rel} block {i}", keys)
            except ValueError as e:
                problems.append(f"{rel} block {i}: YAML error: {e}")
        for target in re.findall(r"!\[\[([^\]|#]+)", text):
            if not os.path.exists(os.path.join(VAULT, target)) and not glob.glob(os.path.join(VAULT, "**", os.path.basename(target)), recursive=True) \
                    and not glob.glob(os.path.join(VAULT, "**", os.path.basename(target) + ".md"), recursive=True):
                problems.append(f"{rel}: embed ![[{target}]] points to nothing")
    print(f"Checked {checked} bases: {len(problems)} possible problems")
    for p in problems:
        print(f"- {p}")
    return problems


def record_alumni(source, counts, reason=""):
    s = state()
    entry = {"date": today().isoformat(), "source": source, "counts": counts, "reason": reason}
    s["alumni_search"] = entry
    save_state(s)
    lines = [f"- Source: {source}"] + [f"- {c}: {n} alumni found" for c, n in counts.items()]
    if reason:
        lines.append(f"- Fallback reason: {reason}")
    set_section(run_note(), "Alumni search", lines)
    return entry


def alumni_line(s, day=None):
    a = s.get("alumni_search") or {}
    if a.get("date") != (day or today()).isoformat():
        return "Alumni search today: not run"
    found = ", ".join(f"{c} {n}" for c, n in a.get("counts", {}).items()) or "no companies searched"
    return f"Alumni search today: {a['source']} ({found})" + (f" | fallback: {a['reason']}" if a.get("reason") else "")


APOLLO_PROFILE = os.path.expanduser("~/.cache/chrome-devtools-mcp/chrome-profile")


def apollo_session(profile=APOLLO_PROFILE, now=None):
    import shutil
    import sqlite3
    import tempfile
    src = next((q for q in (os.path.join(profile, "Default", "Network", "Cookies"), os.path.join(profile, "Default", "Cookies")) if os.path.exists(q)), "")
    if not src:
        return False, "no cookie store in the chrome-devtools profile"
    with tempfile.TemporaryDirectory() as tmp:
        dst = os.path.join(tmp, "c.db")
        shutil.copy(src, dst)
        rows = sqlite3.connect(dst).execute("select name, expires_utc from cookies where host_key like '%apollo.io' and name in ('remember_token_leadgenie_v2', 'app_token')").fetchall()
    now = now or datetime.datetime.now(datetime.timezone.utc)
    live = {}
    for name, exp in rows:
        when = datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc) + datetime.timedelta(microseconds=exp)
        if when > now:
            live[name] = when
    if "remember_token_leadgenie_v2" not in live:
        return False, "Apollo is signed out in the chrome-devtools profile (no live remember token)"
    left = (live["remember_token_leadgenie_v2"] - now).days
    return True, f"signed in (remember token valid {left} more days, until {live['remember_token_leadgenie_v2']:%Y-%m-%d})" + (" - sign in again soon" if left < 4 else "")


def preflight(extra=None):
    import subprocess
    lines = []
    if not extra:
        try:
            open(os.path.join(VAULT, "Agent", "Instructions.md"), encoding="utf-8").read(100)
            lines.append("- Vault: ok")
        except OSError as e:
            lines.append(f"- Vault: FAILED ({e}); continuing with project data")
        r = subprocess.run(["curl", "-s", "-o", os.devnull, "-w", "%{http_code}", "-m", "15", "-A", "Mozilla/5.0", "https://app.apollo.io/"], capture_output=True, text=True)
        if r.stdout.strip()[:1] in ("2", "3"):
            lines.append(f"- Apollo reachable: ok (HTTP {r.stdout.strip()})")
        else:
            lines.append(f"- Apollo reachable: FAILED (HTTP {r.stdout.strip() or 'none'} {r.stderr.strip()[:80]}); alumni search falls back to the free API search")
        ok, why = apollo_session()
        lines.append(f"- Apollo session (chrome-devtools profile): {'ok, ' if ok else 'FAILED, '}{why}")
        locked = __import__("plat").screen_locked()
        lines.append(f"- Screen: {'locked' if locked else 'unlocked'}")
    else:
        lines = [f"- {x}" for x in extra]
    path = run_note()
    old = [l for l in section_lines(path, "Preflight") if not any(l.startswith(n.split(":")[0]) for n in lines)]
    set_section(path, "Preflight", old + lines)
    return lines


def sync_missed():
    s = state()
    open_alerts = [a["detail"] for a in s.get("missed_runs", []) if not a.get("shown")]
    set_props(note("Agent", "State"), {"missed_runs": open_alerts})


ROLE_ARCHIVE_DAYS = 30


def role_id(url):
    import hashlib
    from common import norm_url
    return hashlib.sha1(norm_url(url).encode()).hexdigest()[:8]


def role_note_name(r):
    import sync_graph
    base = sync_graph.safe_name(" ".join(f"{r['company']} - {r['title']}".split()))[:90].rstrip(" .-")
    return f"{base} - {role_id(r['url'])}"


LEVEL_WORDS = re.compile(r"\b(all levels?|new grads?|new graduates?|university grad(uate)?s?|college grad(uate)?s?|recent grad(uate)?s?|entry level|"
                         r"early careers?|campus|graduate|20\d\d|i{1,3}|iv|[0-4])\b")
FUZZY, POSSIBLE = 0.85, 0.70
MATCH_LOG = "logs/role_reconcile.log"


def norm_title(t):
    import pay
    def paren(m):
        inner = m.group(1)
        bare = LEVEL_WORDS.sub(" ", re.sub(r"[^a-z0-9 ]", " ", inner.lower()))
        bare = re.sub(r"\b\d+\b", " ", bare).strip()
        return " " if not bare or pay.state_of(inner) or re.search(r"remote|united states|\busa?\b|\bnyc\b|hybrid|onsite", inner, re.I) else f" {inner} "
    t = re.sub(r"\(([^)]*)\)", paren, str(t or ""))
    t = re.sub(r"^\[[^\]]*\]\s*", "", t)
    parts = re.split(r"\s+[-–—|,]\s+", t)
    keep = [x for i, x in enumerate(parts) if i == 0 or not (pay.state_of(x) or re.search(r"remote|united states|\busa?\b|hybrid|onsite", x, re.I))]
    t = re.sub(r"[^a-z0-9 ]", " ", " ".join(keep).lower().replace("-", " "))
    return " ".join(LEVEL_WORDS.sub(" ", t).split())


def norm_company(c):
    import pay
    return pay.employer_key(unlink(c))


def applied_sources():
    out = []
    for f in sorted(glob.glob(os.path.join(VAULT, "Applications", "*.md"))):
        p = props(f)
        if p.get("role"):
            out.append({"company": unlink(p.get("company")), "role": str(p["role"]), "link": str(p.get("link") or ""), "status": str(p.get("status") or ""),
                        "from": "Applications/" + os.path.basename(f)[:-3]})
    for a in read_csv("applications.csv"):
        if a.get("confirmed") != "no" and a.get("company"):
            out.append({"company": a["company"], "role": a.get("role", ""), "link": a.get("matched_role_url", ""), "status": a.get("status", ""),
                        "from": "applications.csv"})
    return out


def app_match(role, apps):
    import difflib
    from common import norm_url, same_company
    link = norm_url(role.get("url", ""))
    for a in apps:
        if a.get("link") and norm_url(a["link"]) == link:
            return "link", a, 1.0
    rc, rt = norm_company(role["company"]), norm_title(role["title"])
    mine = [a for a in apps if norm_company(a["company"]) == rc or same_company(a["company"], role["company"])]
    if not rt:
        return None, None, 0.0
    for a in mine:
        if norm_company(a["company"]) == rc and norm_title(a["role"]) == rt:
            return "title", a, 1.0
    best, score = None, 0.0
    for a in mine:
        at = norm_title(a["role"])
        if at:
            sc = difflib.SequenceMatcher(None, rt, at).ratio()
            if sc > score:
                best, score = a, sc
    if score >= FUZZY:
        return "fuzzy", best, score
    if score >= POSSIBLE:
        return "possible", best, score
    return None, None, score


def reconcile(roles, apps):
    res = {"scanned": 0, "archived": [], "fuzzy": [], "possible": [], "changed": False}
    for r in roles:
        if r["status"] == "skipped" or not r.get("url"):
            continue
        res["scanned"] += 1
        kind, a, sc = app_match(r, apps)
        if kind == "possible" and r["status"] != "applied":
            res["possible"].append((r, a, sc))
        if kind in ("link", "title", "fuzzy"):
            if kind == "fuzzy":
                res["fuzzy"].append((r, a, sc))
            if r["status"] != "applied":
                r["status"] = "applied"
                res["changed"] = True
                res["archived"].append((r, a, kind, sc))
    return res


def log_reconcile(res):
    from common import path
    if res["fuzzy"]:
        os.makedirs(path("logs"), exist_ok=True)
        with open(path(MATCH_LOG), "a", encoding="utf-8") as f:
            for r, a, sc in res["fuzzy"]:
                f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} fuzzy {sc:.2f} | role: {r['company']}: {r['title']} | application: {a['company']}: {a['role']} ({a['from']})\n")
    try:
        lines = [f"- {r['company']}: {' '.join(r['title'].split())} | application: {a['role']} ({a['from']}) | similarity {sc:.2f}" for r, a, sc in res["possible"]]
        if lines:
            set_section(run_note(), "Possible matches", ["Roles that look like applications but were not archived (similarity 0.70-0.85); check them yourself."] + lines)
        else:
            remove_section(run_note(), "Possible matches")
    except OSError:
        pass


def role_text(p):
    def val(k, v):
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, int):
            return str(v)
        if k in ("first_seen", "posted", "digest_date", "last_checked", "closed_date") and re.fullmatch(r"\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?)?", str(v)):
            return str(v)
        return json.dumps(str(v), ensure_ascii=False) if v != "" else ""
    return "---\n" + "\n".join(f"{k}: {val(k, v)}".rstrip() for k, v in p.items()) + "\n---\n"


def replied_company_keys():
    from common import load_json
    return {norm_company(e["company"]) for e in load_json("data/replied_labels.json", {}).values() if e.get("company")} - {""}


def role_notes(roles, pay, digested, day, closed_folder=False):
    import discover
    contacts = replied_company_keys()
    from common import company_suppressed, norm_url, suppressed
    from pay import display as pay_display
    _, sup = suppressed()
    out = {}
    for r in roles:
        if r["status"] == "skipped" or company_suppressed(r["company"], sup) or not r.get("url"):
            continue
        rid = role_id(r["url"])
        if rid in out:
            continue
        rt = discover.role_tier(r, pay)
        applied = r["status"] == "applied"
        closed = r["status"] == "closed"
        status = "applied" if applied else "closed" if closed else "seen" if (r.get("digest_date") or norm_url(r["url"]) in digested) else "new"
        old = closed and r.get("closed_date") and (day - datetime.date.fromisoformat(r["closed_date"][:10])).days > ROLE_ARCHIVE_DAYS
        folder = os.path.join("Roles", "Archive", "Applied") if applied else (
            os.path.join("Roles", "Archive", "Closed") if closed and closed_folder else os.path.join("Roles", "Archive") if old else "Roles")
        p = {"company": " ".join(r["company"].split()), "title": " ".join(r["title"].split()), "location": " ".join(r["location"].split()),
             "region": discover.region_of(r["location"]), "pay": r.get("pay_range", ""), "pay_display": pay_display(r), "pay_low": int(r["pay_low"]) if r.get("pay_low") else "",
             "pay_high": int(r["pay_high"]) if r.get("pay_high") else "", "pay_basis": r.get("pay_basis", ""), "pay_confidence": r.get("pay_confidence", ""),
             "pay_est": r.get("pay_est") == "true", "tier": rt, "contact": norm_company(r["company"]) in contacts, "link": r["url"], "source": r.get("sources", ""),
             "first_seen": r.get("first_seen", ""), "posted": r.get("posted_date", ""), "status": status, "applied": applied,
             "digest_date": r.get("digest_date", ""), "last_checked": r.get("last_checked", ""), "closed": closed,
             "closed_date": r.get("closed_date", "") if closed else ""}
        out[rid] = (folder, role_note_name(r), role_text(p))
    return out


def sync_roles(day=None, apps=None):
    from common import ROLE_COLS, load_json, norm_url
    day = day or today()
    s = state()
    roles = read_csv("roles.csv")
    rec = reconcile(roles, applied_sources() if apps is None else apps)
    if rec["changed"]:
        write_csv("roles.csv", ROLE_COLS, roles)
    log_reconcile(rec)
    want = role_notes(roles, load_json("data/pay.json", {}), {norm_url(u) for u in s.get("digested_urls", [])}, day,
                      os.path.exists(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "closed_approved")))
    have = {}
    for f in glob.glob(os.path.join(VAULT, "Roles", "**", "*.md"), recursive=True):
        m = re.search(r" - ([0-9a-f]{8})\.md$", f)
        if m:
            have.setdefault(m.group(1), []).append(f)
    counts = {"created": 0, "updated": 0, "moved": 0, "closed": 0, "duplicates removed": 0}
    for d in ("Applied", "Closed"):
        os.makedirs(os.path.join(VAULT, "Roles", "Archive", d), exist_ok=True)
    for rid, (folder, name, text) in want.items():
        dest = os.path.join(VAULT, folder, name + ".md")
        cur = have.pop(rid, [])
        src = dest if dest in cur else (cur[0] if cur else None)
        for extra in [f for f in cur if f != src]:
            os.remove(extra)
            counts["duplicates removed"] += 1
        if src and src != dest:
            os.replace(src, dest)
            counts["moved"] += 1
        old = open(dest, encoding="utf-8").read() if os.path.exists(dest) else None
        if old != text:
            open(dest, "w", encoding="utf-8").write(text)
            counts["created" if old is None else "updated"] += 1
    for rid, files in have.items():
        for f in files:
            if os.sep + os.path.join("Archive", "Applied") + os.sep in f:
                continue
            text = open(f, encoding="utf-8").read()
            new = re.sub(r"^status: .*$", 'status: "closed"', text, count=1, flags=re.M)
            dest = os.path.join(VAULT, "Roles", "Archive", os.path.basename(f))
            if new != text or f != dest:
                open(f, "w", encoding="utf-8").write(new)
                os.replace(f, dest)
                counts["closed"] += 1
    live = sum(1 for f, _, _ in want.values() if f == "Roles")
    applied = sum(1 for f, _, _ in want.values() if f.endswith("Applied"))
    print(f"Role notes: {len(want)} roles ({live} in Roles, {applied} archived as applied, {len(want) - live - applied} archived closed); "
          + ", ".join(f"{k} {v}" for k, v in counts.items()) + f"; reconcile: {len(rec['archived'])} newly applied, {len(rec['fuzzy'])} fuzzy, "
          f"{len(rec['possible'])} possible matches")
    counts["reconcile"] = rec
    return counts


def apps_signature():
    import hashlib
    rows = sorted(f"{a['company']}|{a['role']}|{a['link']}" for a in applied_sources())
    return hashlib.sha1("\n".join(rows).encode()).hexdigest()


def reconcile_if_apps_changed():
    from common import path
    sig, f = apps_signature(), path("data", "apps_signature.txt")
    if os.path.exists(f) and open(f).read().strip() == sig:
        return None
    c = sync_roles()
    open(f, "w").write(sig)
    return c
