import csv
import datetime
import glob
import json
import os
import re
import subprocess
import sys
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
try:
    from common import same_company
except Exception:
    def same_company(a, b):
        return norm(a) == norm(b)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ROOT, "logs", "sync_graph.log")
try:
    import me
    DEFAULT_VAULT = me.VAULT
except Exception:
    DEFAULT_VAULT = os.path.expanduser("~/JobSearch")

STAGE_RANK = ["accepted", "offer", "interview", "assessment", "applied", "rejected", "target"]
STAGE_MAP = {
    "offer_accepted": "accepted",
    "accepted": "accepted",
    "offer": "offer",
    "offered": "offer",
    "interview": "interview",
    "interviewing": "interview",
    "assessment": "assessment",
    "applied": "applied",
    "rejected": "rejected",
    "target": "target",
    "no_application": "target",
}
CONTACT_STATES = ["replied", "thread", "noreply", "unsent"]
HUB = '"[[Dashboard]]"'
UNNAMED = "(role not named)"

SUN_COLOR = 0xFFD76A
GREEN_COLORS = {
    "accepted": 0x00963C,
    "offer": 0x1FBF5B,
    "interview": 0x86EFAC,
    "replied": 0x4ADE80,
}
CONTACT_COLORS = {
    "replied": GREEN_COLORS["replied"],
    "thread": 0xBE93FF,
    "noreply": 0x8250E0,
    "unsent": 0x4A2D8F,
}
COMPANY_COLORS = {
    "accepted": GREEN_COLORS["accepted"],
    "offer": GREEN_COLORS["offer"],
    "interview": GREEN_COLORS["interview"],
    "assessment": 0x5B8CFF,
    "applied": 0x3A5CFF,
    "rejected": 0x2E3FB8,
    "target": 0x232C80,
}
APPLICATION_COLORS = {
    "accepted": GREEN_COLORS["accepted"],
    "offer": GREEN_COLORS["offer"],
    "interview": GREEN_COLORS["interview"],
    "assessment": 0xFF7AE6,
    "applied": 0xE040C8,
    "rejected": 0xA62B96,
    "target": 0x6B1F66,
}
SEARCH = '-path:Templates -path:Runs -path:Agent -path:"Interview Prep" -path:Organizations -path:Roles -file:.base -file:Welcome -file:Untitled'
GRAPH_SETTINGS = {
    "search": SEARCH,
    "showOrphans": True,
    "hideUnresolved": False,
    "showTags": False,
    "collapse-color-groups": False,
    "repelStrength": 12,
    "linkDistance": 130,
    "scale": 0.8,
    "linkStrength": 0.7,
    "centerStrength": 0.25,
    "nodeSizeMultiplier": 1.9,
    "lineSizeMultiplier": 0.8,
    "textFadeMultiplier": -2.5,
}


WIKI = re.compile(r"(!?)\[\[([^\]\n]+?)\]\]")
MDLINK = re.compile(r"(?<!!)\[[^\]\n]*\]\(([^)\s]+)\)")
CODE = re.compile(r"(```.*?```|`[^`\n]*`)", re.S)
LEVELS = ("Companies", "Contacts", "Applications")


def link_target(raw):
    t = raw.split("|")[0].split("#")[0].strip()
    return t[:-3] if t.endswith(".md") else t


def is_file(t):
    return "." in t.split("/")[-1]


def unlink(text, keep=lambda t: False):
    def sub(m):
        t = link_target(m.group(2))
        if (m.group(1) and is_file(t)) or keep(t):
            return m.group(0)
        return m.group(2).split("|", 1)[1] if "|" in m.group(2) else (t.split("/")[-1] or m.group(2))
    parts = CODE.split(text)
    return "".join(x if i % 2 else WIKI.sub(sub, x) for i, x in enumerate(parts))


def note_links(text):
    t = CODE.sub("", text)
    out = [link_target(m.group(2)) for m in WIKI.finditer(t) if not (m.group(1) and is_file(link_target(m.group(2))))]
    out += [link_target(urllib.parse.unquote(m.group(1))) for m in MDLINK.finditer(t) if ":" not in m.group(1)]
    return [x for x in out if x]


def list_lines(key, names):
    return [key + ":"] + ['  - "[[' + n + ']]"' for n in names] if names else [key + ": []"]


def strip_link_lines(body):
    rest = [l for l in body.split("\n") if not re.match(r"^(Company|Organization):\s*\[\[[^\]]*\]\]\s*$|^Links:(\s*\|?\s*\[\[[^\]]*\]\])+\s*$", l)
            and l.strip() != "Back to [[Dashboard]]."]
    while rest and not rest[0].strip():
        rest.pop(0)
    return "\n" + "\n".join(rest) if rest else "\n"


def log(msg):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a") as f:
        f.write(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S") + " " + msg + "\n")


def note_name(name):
    return re.sub(r'[\\/:*?"<>|#^\[\]]', "", str(name)).strip()


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|#^\[\]]', "-", s)
    s = re.sub(r"\s+", " ", s).strip(" .-")
    return s[:110].strip(" .-")


def split_note(text):
    m = re.match(r"---\n(?:(.*?)\n)?---[ \t]*(?:\n|\Z)(.*)", text, re.S)
    if not m:
        return None, text
    return (m.group(1).split("\n") if m.group(1) is not None else []), m.group(2)


def join_note(lines, body):
    return "---\n" + "".join(l + "\n" for l in lines) + "---\n" + body


def key_span(lines, key):
    for i, line in enumerate(lines):
        if re.match(r"^" + re.escape(key) + r":", line):
            j = i + 1
            while j < len(lines) and re.match(r"^\s+-(\s|$)", lines[j]):
                j += 1
            return i, j
    return None


def unquote(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v


def get_scalar(lines, key):
    span = key_span(lines, key)
    if not span:
        return ""
    return unquote(lines[span[0]].split(":", 1)[1])


def get_list(lines, key):
    span = key_span(lines, key)
    if not span:
        return []
    i, j = span
    head = lines[i].split(":", 1)[1].strip()
    if head.startswith("[") and head.endswith("]"):
        return [unquote(x) for x in head[1:-1].split(",") if unquote(x)]
    if head:
        return [unquote(head)]
    return [unquote(re.sub(r"^\s+-\s*", "", l)) for l in lines[i + 1:j] if unquote(re.sub(r"^\s+-\s*", "", l))]


def replace_key(lines, key, new):
    lines = list(lines)
    span = key_span(lines, key)
    if span:
        lines[span[0]:span[1]] = new
    else:
        lines += new
    return lines


def set_scalar(lines, key, value):
    return replace_key(lines, key, [key + ": " + value])


def set_tags(lines, tag):
    tags = []
    for t in get_list(lines, "tags"):
        t = t.lstrip("#")
        if not t.startswith("gs/") and t not in tags:
            tags.append(t)
    if tag:
        tags.append(tag)
    if not tags:
        return replace_key(lines, "tags", []) if key_span(lines, "tags") else lines
    return replace_key(lines, "tags", ["tags:"] + ["  - " + t for t in tags])


def gs_tags(lines):
    return [t.lstrip("#") for t in get_list(lines, "tags") if t.lstrip("#").startswith("gs/")]


def norm_stage(s):
    s = (s or "").strip().lower()
    s = re.sub(r"\s*\(.*\)$", "", s)
    return STAGE_MAP.get(s, "applied")


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def role_key(role):
    r = norm(role)
    return "" if not r or r.startswith("role not named") else r


TABLE_HEAD = "| Role | Applied | Status | Starred | Source |\n|---|---|---|---|---|\n"


def table_span(body):
    return re.search(r"(^## Applications[ \t]*\n)(.*?)(?=^## |\Z)", body, re.S | re.M)


def parse_table(body):
    m = table_span(body)
    rows = []
    if not m:
        return rows
    for line in m.group(2).split("\n"):
        if line.startswith("|") and not line.startswith("|---") and not line.startswith("| Role"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 3 and cells[0]:
                rows.append(
                    {
                        "role": cells[0],
                        "date": cells[1],
                        "status": norm_stage(cells[2]),
                        "starred": len(cells) > 3 and cells[3].lower() in ("yes", "true", "x"),
                        "source": cells[4] if len(cells) > 4 else "",
                    }
                )
    return rows


class Sync:
    def __init__(self, vault, dry=False, apps_csv=None):
        self.vault = vault
        self.dry = dry
        self.apps_csv = apps_csv
        self.counts = {"created": 0, "updated": 0, "unchanged": 0}
        self.changed = []
        self.removed = []
        self.tag_counts = {}
        self.table_changes = []
        self.problems = []
        self.app_rows = 0
        self.app_notes = set()
        self.graph = ""
        self.overlay = {}
        self.people = {}
        self.jobs = {}

    def path(self, *p):
        return os.path.join(self.vault, *p)

    def read(self, path):
        if path in self.overlay:
            return self.overlay[path]
        return open(path, encoding="utf-8").read() if os.path.exists(path) else None

    def put(self, path, text):
        if self.dry:
            self.overlay[path] = text
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)

    def write(self, path, text):
        old = self.read(path)
        if old == text:
            self.counts["unchanged"] += 1
            return False
        self.counts["created" if old is None else "updated"] += 1
        self.changed.append(os.path.relpath(path, self.vault))
        self.put(path, text)
        return True

    def bump(self, kind, tag):
        k = kind + " " + (tag or "(none)")
        self.tag_counts[k] = self.tag_counts.get(k, 0) + 1

    def companies(self):
        return self.names("Companies")

    def names(self, folder):
        d = self.path(folder)
        disk = {f[:-3] for f in os.listdir(d) if f.endswith(".md")} if os.path.isdir(d) else set()
        extra = {os.path.basename(p)[:-3] for p in self.overlay if os.path.dirname(p) == d and p.endswith(".md")}
        return sorted(disk | extra)

    def read_apps(self):
        if not self.apps_csv or not os.path.exists(self.apps_csv):
            return []
        return [a for a in csv.DictReader(open(self.apps_csv, encoding="utf-8")) if a.get("confirmed", "") != "no" and a.get("company")]

    def company_for(self, company, role, names, tables):
        exact = note_name(company)
        if exact in names:
            return exact
        for n in names:
            if same_company(n, company):
                return n
        for n in names:
            if norm(n).startswith(norm(company) + " ") and any(role_key(r["role"]) == role_key(role) for r in tables.get(n, [])):
                return n
        return exact

    def sync_tables(self):
        apps = self.read_apps()
        if not apps:
            return
        names = self.companies()
        tables = {}
        for n in names:
            _, body = split_note(self.read(self.path("Companies", n + ".md")))
            tables[n] = parse_table(body)
        edits = {}
        for a in apps:
            n = self.company_for(a["company"], a["role"], names, tables)
            edits.setdefault(n, []).append(a)
            if a.get("job_number"):
                self.jobs[(norm(n), role_key(a["role"]))] = a["job_number"]
        for n, rows in sorted(edits.items()):
            p = self.path("Companies", n + ".md")
            text = self.read(p)
            if text is None:
                tpl = self.path("Templates", "Company.md")
                text = open(tpl, encoding="utf-8").read() if os.path.exists(tpl) else "---\ntype: company\n---\n\n# Notes\n"
                self.table_changes.append(f"{n}: company note created")
            lines, body = split_note(text)
            m = table_span(body)
            block = m.group(2) if m else ""
            tlines = block.strip("\n").split("\n") if block.strip() else []
            orig = list(tlines)
            if not any(l.startswith("| Role") for l in tlines):
                tlines = TABLE_HEAD.rstrip("\n").split("\n") + tlines
            for a in rows:
                want = a.get("status") or "applied"
                hit = None
                for i, l in enumerate(tlines):
                    if l.startswith("|") and not l.startswith("|---") and not l.startswith("| Role"):
                        cells = [c.strip() for c in l.strip().strip("|").split("|")]
                        if cells and role_key(cells[0]) == role_key(a["role"]):
                            hit = (i, cells)
                            break
                if hit:
                    i, cells = hit
                    if len(cells) >= 3 and norm_stage(cells[2]) != norm_stage(want):
                        self.table_changes.append(f"{n}: {cells[0]} {cells[2]} -> {want}")
                        cells[2] = want
                        tlines[i] = "| " + " | ".join(cells) + " |"
                    star = "yes" if (a.get("starred") or "").lower() == "yes" else ""
                    if len(cells) >= 4 and (cells[3].lower() in ("yes", "true", "x")) != bool(star):
                        self.table_changes.append(f"{n}: {cells[0]} star {'on' if star else 'off'}")
                        cells[3] = star
                        tlines[i] = "| " + " | ".join(cells) + " |"
                else:
                    role = a["role"].strip() or UNNAMED
                    src = (a.get("source_email") or "").replace("|", "/")
                    star = "yes" if (a.get("starred") or "").lower() == "yes" else ""
                    tlines.append("| " + " | ".join([role.replace("|", "/"), a.get("date_applied", ""), want, star, src]) + " |")
                    self.table_changes.append(f"{n}: added {role} ({want})")
            if tlines == orig:
                continue
            new_block = "\n".join(tlines) + "\n\n"
            if m:
                rest = body[m.end(2):]
                body = body[:m.start(2)] + "\n" + new_block.rstrip("\n") + ("\n\n" + rest if rest else "\n")
            else:
                body = body.rstrip("\n") + "\n\n## Applications\n\n" + new_block.rstrip("\n") + "\n"
            self.put(p, join_note(lines, body) if lines is not None else body)

    def company_rows(self, lines, body):
        rows = parse_table(body)
        if not rows and norm_stage(get_scalar(lines, "status")) != "target":
            roles = get_list(lines, "role")
            dates = get_list(lines, "date_applied")
            st = norm_stage(get_scalar(lines, "status"))
            rows = [{"role": r, "date": dates[i] if i < len(dates) else "", "status": st, "starred": False, "source": ""} for i, r in enumerate(roles)]
        return rows

    def applications_and_companies(self):
        adir = self.path("Applications")
        for name in self.companies():
            path = self.path("Companies", name + ".md")
            text = self.read(path)
            lines, body = split_note(text)
            lines = lines or []
            rows = self.company_rows(lines, body)
            used = set()
            stages = []
            for row in rows:
                base = safe_name(name + " - " + row["role"])
                fname = base
                if fname in used:
                    fname = safe_name(base + " " + row["date"])
                n = 2
                while fname in used:
                    fname = base + " " + str(n)
                    n += 1
                used.add(fname)
                self.app_notes.add(fname)
                self.app_rows += 1
                stages.append(row["status"])
                apath = os.path.join(adir, fname + ".md")
                tag = "gs/" + row["status"]
                if os.path.exists(apath):
                    old = self.read(apath)
                    alines, abody = split_note(old)
                    alines = alines or []
                    alines = set_scalar(alines, "status", row["status"])
                    alines = set_scalar(alines, "starred", "true" if row["starred"] else "false")
                    if self.jobs.get((norm(name), role_key(row["role"]))):
                        alines = set_scalar(alines, "job_number", '"' + self.jobs[(norm(name), role_key(row["role"]))] + '"')
                    alines = set_tags(alines, tag)
                    alines = set_scalar([unlink(l) for l in alines], "company", '"[[' + name + ']]"')
                    self.write(apath, join_note(alines, unlink(strip_link_lines(abody))))
                else:
                    fm = [
                        "type: application",
                        'company: "[[' + name + ']]"',
                        'role: "' + row["role"].replace('"', "'") + '"',
                        'date_applied: "' + row["date"] + '"',
                        "status: " + row["status"],
                        "starred: " + ("true" if row["starred"] else "false"),
                    ]
                    if self.jobs.get((norm(name), role_key(row["role"]))):
                        fm.append('job_number: "' + self.jobs[(norm(name), role_key(row["role"]))] + '"')
                    if row["source"]:
                        fm.append('source: "' + row["source"].replace('"', "'") + '"')
                    fm = set_tags(fm, tag)
                    self.write(apath, join_note(fm, "\n"))
                self.bump("application", tag)
            best = norm_stage(get_scalar(lines, "status")) if get_scalar(lines, "status") else "target"
            if stages:
                best = sorted(stages, key=STAGE_RANK.index)[0]
            lines = set_tags([unlink(l) for l in lines], "gs/" + best)
            lines = set_scalar(lines, "hub", HUB)
            lines = replace_key(lines, "people", list_lines("people", self.people.get(name, [])))
            lines = replace_key(lines, "applications", list_lines("applications", sorted(used)))
            self.write(path, join_note(lines, unlink(strip_link_lines(body)) if body.strip() else body))
            self.bump("company", "gs/" + best)
        for fn in [n + ".md" for n in self.names("Applications")]:
            if fn[:-3] in self.app_notes:
                continue
            apath = os.path.join(adir, fn)
            alines, abody = split_note(self.read(apath))
            alines = alines or []
            alines = set_scalar(alines, "status", "removed")
            alines = set_tags(alines, None)
            self.write(apath, join_note(alines, abody))
            self.removed.append(fn[:-3])
            self.bump("application", "removed")

    def contacts(self):
        d = self.path("Contacts")
        if not os.path.isdir(d):
            return
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".md"):
                continue
            path = os.path.join(d, fn)
            state = self.tag_contact(path)
            self.bump("contact", "gs/" + state)

    def tag_contact(self, path):
        lines, body = split_note(self.read(path))
        lines = lines or []
        state = contact_state(lines)
        co = self.contact_company(lines)
        lines = [unlink(l) for l in lines if not l.startswith("hub:")]
        if co:
            lines = set_scalar(lines, "company", '"[[' + co + ']]"')
        self.write(path, join_note(set_tags(lines, "gs/" + state), unlink(strip_link_lines(body))))
        return state

    def contact_company(self, lines):
        return note_name(re.sub(r"^\[\[(.*?)(\|.*)?\]\]$", r"\1", get_scalar(lines, "company")).strip())

    def contact_companies(self):
        names = set(self.companies())
        self.people = {}
        for n in self.names("Contacts"):
            lines, _ = split_note(self.read(self.path("Contacts", n + ".md")))
            co = self.contact_company(lines or [])
            if not co:
                continue
            if co not in names:
                tpl = self.path("Templates", "Company.md")
                text = open(tpl, encoding="utf-8").read() if os.path.exists(tpl) else "---\ntype: company\n---\n\n# Notes\n"
                self.write(self.path("Companies", co + ".md"), text)
                self.table_changes.append(f"{co}: company note created for contact {n}")
                names.add(co)
            self.people.setdefault(co, []).append(n)

    def dashboard(self):
        path = self.path("Dashboard.md")
        text = self.read(path) or "---\ntype: dashboard\n---\n\n# Job Search Dashboard\n"
        names = self.companies()
        block = ("## Companies\n\nEvery company note (" + str(len(names)) + "). Each company links its contacts and applications; "
                 "nothing else links here.\n\n" + " · ".join("[[" + n + "]]" for n in names) + "\n\n")
        text = unlink(re.sub(r"^## Companies\n.*?(?=^## |\Z)", "", text, flags=re.S | re.M))
        m = re.search(r"^## Applications\n", text, re.M)
        text = text[:m.start()] + block + text[m.start():] if m else text.rstrip("\n") + "\n\n" + block.rstrip("\n") + "\n"
        self.write(path, text)

    def others(self):
        for f in sorted(glob.glob(os.path.join(self.vault, "**", "*.md"), recursive=True)):
            rel = os.path.relpath(f, self.vault)
            if rel == "Dashboard.md" or rel.split(os.sep)[0] in LEVELS:
                continue
            text = self.read(f)
            new = unlink(re.sub(r"^Links: (\[\[)?Dashboard\b[^\n]*\n\n?", "", text, flags=re.M)) if rel.startswith("Runs" + os.sep) else unlink(text, keep=lambda t: t.split("/")[-1] != "Dashboard")
            if new != text:
                self.write(f, new)

    def link_report(self):
        files = {}
        for f in glob.glob(os.path.join(self.vault, "**", "*.md"), recursive=True) + [p for p in self.overlay if p.endswith(".md")]:
            files[os.path.relpath(f, self.vault)[:-3].replace(os.sep, "/")] = self.read(f)
        base = {}
        for n in sorted(files, key=lambda n: (n.count("/"), n)):
            base.setdefault(n.split("/")[-1].lower(), n)

        def res(t):
            return t if t in files else base.get(t.split("/")[-1].lower(), "unresolved " + t)
        links = {n: [res(t) for t in note_links(text) if res(t) != n] for n, text in files.items()}
        comp = {n for n in files if n.startswith("Companies/")}
        own, off = {}, []
        for n in sorted(links):
            ls, top = links[n], n.split("/")[0] if "/" in n else ""
            if n != "Dashboard" and top != "Companies" and "Dashboard" in ls:
                off.append(f"{n}: links to the Dashboard")
            if top in ("Contacts", "Applications"):
                if len(ls) != 1 or ls[0] not in comp:
                    off.append(f"{n}: {len(ls)} outgoing links ({', '.join(ls) or 'none'}), needs exactly one, to its company")
                cos = [x for x in ls if x in comp]
                if cos and not (top == "Applications" and get_scalar(split_note(files[n])[0] or [], "status") == "removed"):
                    own[n] = cos[0]
            if "Action Items" in ls:
                off.append(f"{n}: links to Action Items, nothing links there")
            if n == "Action Items" and set(ls) - comp:
                off.append(f"Action Items: links to {', '.join(sorted(set(ls) - comp))}, not a company note")
            if top in ("Runs", "Roles") and ls:
                off.append(f"{n}: {len(ls)} wikilinks, {top} notes have none")
        dash = set(links.get("Dashboard", []))
        off += [f"Dashboard: links to {t}, not a company note" for t in sorted(dash - comp)]
        off += [f"{c}: not linked from the Dashboard" for c in sorted(comp - dash)]
        for c in sorted(comp):
            mine = {n for n, o in own.items() if o == c}
            off += [f"{c}: links to {t}, not the Dashboard or its own contacts and applications" for t in sorted(set(links[c]) - mine - {"Dashboard"})]
            off += [f"{c}: missing link to {t}" for t in sorted(mine - set(links[c]))]
            if "Dashboard" not in links[c]:
                off.append(f"{c}: no link to the Dashboard")
        return {"companies": len(comp), "dashboard_out": len(dash), "to_dashboard": sum(1 for ls in links.values() if "Dashboard" in ls),
                "offenders": off}

    def graph_config(self):
        path = self.path(".obsidian", "graph.json")
        try:
            cur = json.load(open(path, encoding="utf-8"))
        except (OSError, ValueError):
            cur = {}
        want = desired_graph(cur)
        if want == cur:
            self.graph = "unchanged"
            return
        if obsidian_running():
            self.graph = "out of date (Obsidian is running)"
            log("graph.json differs but Obsidian is running; write skipped")
            print("graph.json out of date, quit Obsidian and rerun sync_graph.py")
            return
        if self.dry:
            self.graph = "would update"
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(want, f, indent=2)
        self.graph = "updated"

    def check(self):
        names = set(self.companies())
        for kind, folder in (("contact", "Contacts"), ("company", "Companies"), ("application", "Applications")):
            d = self.path(folder)
            for fn in sorted(os.listdir(d)) if os.path.isdir(d) else []:
                if not fn.endswith(".md"):
                    continue
                lines, _ = split_note(open(os.path.join(d, fn), encoding="utf-8").read())
                lines = lines or []
                tags = gs_tags(lines)
                removed = kind == "application" and get_scalar(lines, "status") == "removed"
                if not removed and len(tags) != 1:
                    self.problems.append(f"{folder}/{fn}: gs tags {tags or 'missing'}")
                if kind == "company" and get_scalar(lines, "hub") != "[[Dashboard]]":
                    self.problems.append(f"{folder}/{fn}: hub missing")
                link = re.sub(r"^\[\[(.*?)(\|.*)?\]\]$", r"\1", get_scalar(lines, "company"))
                if kind == "application" and not removed and link not in names:
                    self.problems.append(f"{folder}/{fn}: company [[{link}]] has no note")
                if kind == "contact" and link and link not in names:
                    self.problems.append(f"{folder}/{fn}: company [[{link}]] has no note")
                if kind == "contact" and not link:
                    self.problems.append(f"{folder}/{fn}: no company")
        self.problems += self.link_report()["offenders"]
        live = sum(1 for f in os.listdir(self.path("Applications")) if f.endswith(".md") and f[:-3] in self.app_notes) if os.path.isdir(self.path("Applications")) else 0
        if live != self.app_rows:
            self.problems.append(f"application notes {live} != application rows {self.app_rows}")

    def run(self):
        self.sync_tables()
        self.contact_companies()
        self.applications_and_companies()
        self.contacts()
        self.dashboard()
        self.others()
        self.graph_config()
        return self

    def report(self):
        out = []
        if self.table_changes:
            out.append("Company Applications tables from applications.csv:")
            out += ["  " + x for x in self.table_changes]
        out.append(f"Notes: created {self.counts['created']}, updated {self.counts['updated']}, unchanged {self.counts['unchanged']}"
                   + (" (dry run, nothing written)" if self.dry else ""))
        out += ["  changed: " + c for c in self.changed[:200]]
        if self.removed:
            out.append("Applications no longer in any company table (status: removed, no gs tag):")
            out += ["  " + r for r in self.removed]
        out.append("graph.json: " + self.graph)
        out.append(f"{'kind':<12} {'tag':<16} {'count':>5}")
        for k in sorted(self.tag_counts):
            kind, tag = k.split(" ", 1)
            out.append(f"{kind:<12} {tag:<16} {self.tag_counts[k]:>5}")
        return "\n".join(out)


def contact_state(lines):
    reply = get_scalar(lines, "reply_status").lower()
    outcome = get_scalar(lines, "outcome").lower()
    status = get_scalar(lines, "status").lower()
    emailed = get_scalar(lines, "date_emailed")
    if "replied" in reply or outcome.startswith("reply") or status == "replied":
        return "replied"
    if "personal thread" in reply:
        return "thread"
    if status == "sent" or emailed:
        return "noreply"
    return "unsent"


def gs_groups():
    groups = []

    def add(query, rgb):
        groups.append({"query": query, "color": {"a": 1, "rgb": rgb}})

    add("file:Dashboard", SUN_COLOR)
    for k, v in CONTACT_COLORS.items():
        add("path:Contacts tag:#gs/" + k, v)
    for k in STAGE_RANK:
        add("path:Companies tag:#gs/" + k, COMPANY_COLORS[k])
    for k in STAGE_RANK:
        add("path:Applications tag:#gs/" + k, APPLICATION_COLORS[k])
    return groups


def desired_graph(cur):
    cfg = dict(cur)
    groups = gs_groups()
    for g in cur.get("colorGroups", []):
        q = g.get("query", "").strip()
        if q in ("path:Contacts", "path:Companies") or "tag:#gs/" in q or q == "file:Dashboard":
            continue
        groups.append(g)
    cfg["colorGroups"] = groups
    cfg.update(GRAPH_SETTINGS)
    return cfg


def obsidian_running():
    return __import__("plat").process_running("Obsidian.exe")


def sync(vault=None, dry=False, apps_csv=None):
    s = Sync(vault or DEFAULT_VAULT, dry, apps_csv if apps_csv is not None else os.path.join(ROOT, "applications.csv")).run()
    s.check()
    log(f"sync{' dry-run' if dry else ''}: created {s.counts['created']} updated {s.counts['updated']} unchanged {s.counts['unchanged']} "
        f"removed {len(s.removed)} tables {len(s.table_changes)} graph.json {s.graph} problems {len(s.problems)}")
    return s


def link_report(vault=None):
    return Sync(vault or DEFAULT_VAULT, True).link_report()


def print_links(r, label=""):
    print(f"Vault links{label}: {r['companies']} company notes | Dashboard outgoing links {r['dashboard_out']} | "
          f"notes linking to the Dashboard {r['to_dashboard']} | offenders {len(r['offenders'])}")
    for o in r["offenders"]:
        print("  - " + o)


def check(vault=None, apps_csv=None):
    s = Sync(vault or DEFAULT_VAULT, True, apps_csv if apps_csv is not None else os.path.join(ROOT, "applications.csv")).run()
    s.check()
    if s.table_changes:
        s.problems.append(f"{len(s.table_changes)} company Applications table changes pending from applications.csv")
    if s.counts["created"] or s.counts["updated"]:
        s.problems.append(f"{s.counts['created'] + s.counts['updated']} notes out of sync: " + ", ".join(s.changed[:10]))
    return s


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    vault = os.path.expanduser(args[0]) if args else DEFAULT_VAULT
    if "--links" in argv:
        r = link_report(vault)
        print_links(r)
        return 1 if r["offenders"] else 0
    if "--check" in argv:
        s = check(vault)
        print(s.report())
        print(f"Check: {len(s.problems)} problems")
        for p in s.problems:
            print("  - " + p)
        return 1 if s.problems else 0
    s = sync(vault, "--dry-run" in argv)
    print(s.report())
    if s.problems:
        print(f"Problems after sync: {len(s.problems)}")
        for p in s.problems:
            print("  - " + p)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
