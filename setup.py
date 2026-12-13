import os as _o
import subprocess as _p
import sys as _s
if __name__ == "__main__" and _s.platform == "win32" and not _s.flags.utf8_mode:
    _o.environ["PYTHONUTF8"] = "1"
    _s.exit(_p.call([_s.executable, "-X", "utf8"] + _s.argv))
import datetime
import getpass
import imaplib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
WIN = sys.platform == "win32"
MAC = sys.platform == "darwin"
HOME = os.path.expanduser("~")
SETTINGS = os.path.join(ROOT, "settings.json")
SERVICE = "recruiter-send"
PY = "python" if WIN else "python3"

FIELDS = [
    ("first", "Your first name", None),
    ("last", "Your last name", None),
    ("pronouns", "Pronouns the agent's notes use for you (he, she or they)", "they"),
    ("timezone", "Your time zone (IANA name, for example America/Chicago)", "America/New_York"),
    ("vault_path", "Folder for your notes vault (Obsidian can open it; any empty or new folder)", "~/JobSearch"),
    ("level_label", "Level you are looking for, in a few words (used in wording)", "new grad or early career"),
    ("top_cities", "Cities you would work in, comma separated (Remote counts; for example New York, Chicago, Remote)", "Remote"),
    ("pay_high", "Yearly pay you consider high, in dollars (tiers 1 and 3)", "120000"),
    ("pay_mid", "Yearly pay you consider acceptable, in dollars (tiers 2 and 4)", "90000"),
    ("target_companies", "Companies you most want, comma separated (blank to add later in target_companies.txt)", ""),
    ("blocked_companies", "Companies to never show or contact, comma separated (blank for none)", ""),
    ("past_employers", "Past employers and internships, comma separated (never cold-emailed; blank for none)", ""),
    ("apps_email", "Gmail address you apply from (blank = role finder only, no email features)", ""),
    ("outreach_email", "A second, separate Gmail address for outreach and the digest (blank to skip)", ""),
    ("phone", "Phone number for your email signature (blank to leave out)", ""),
    ("linkedin_slug", "LinkedIn handle, the part after linkedin.com/in/ (blank to leave out)", ""),
    ("school", "School name, if you want it in your intro and alumni search (blank to skip)", ""),
    ("school_short", "School short name or abbreviation (blank to skip)", ""),
    ("school_domain", "School email domain, for example example.edu (blank to skip)", ""),
    ("degree", "Degree line for your signature, for example B.A. Economics (blank to skip)", ""),
    ("grad", "Graduation month and year, for example May 2030 (blank to skip)", ""),
    ("intro_line", "One line that says who you are, used in emails (blank to build it from the answers above)", ""),
    ("title_line", "Signature line under your name (blank to leave out)", ""),
    ("brand_color", "Accent color for your email signature, hex", "#1F4E79"),
    ("affiliations", "Organizations you belong to, comma separated, used to find fellow members (blank turns this off)", ""),
    ("apollo_credits", "Apollo credits you can spend per weekday (0 if you will not use outreach)", "0"),
    ("firecrawl_credits", "Firecrawl credits you can spend per month (0 if you will not use Firecrawl)", "0"),
    ("daily_ceiling", "Most new outreach drafts per day, once you turn outreach on", "10"),
    ("company_cap", "Most new outreach drafts per company per day", "2"),
    ("send_start", "Earliest time queued emails may send (24-hour HH:MM)", "08:00"),
    ("send_end", "Latest time first emails may send (24-hour HH:MM)", "13:00"),
    ("run_time", "Time the daily run may start (24-hour HH:MM)", "06:00"),
    ("resume", "Path to your resume PDF (blank to add it later as resume.pdf)", ""),
]

LISTS = [
    ("experience", "Experience, one per line: employer, title, dates and one real result (blank line to finish)"),
    ("projects", "Projects, one per line: what you built, your part, the real result (blank line to finish)"),
    ("leadership", "Organizations and leadership roles, one per line (blank line to finish)"),
    ("avoid", "Anything you never want mentioned in an email, one per line (blank line to finish)"),
]


def say(msg=""):
    print(msg, flush=True)


def num(v, default=0):
    digits = re.sub(r"[^0-9]", "", str(v).split(".")[0])
    return int(digits) if digits else default


def hhmm(v, default):
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(v))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return default
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def names(v):
    return [x.strip() for x in str(v or "").split(",") if x.strip()]


def read(prompt, secret=False):
    try:
        return (getpass.getpass if secret else input)(prompt).strip()
    except EOFError:
        raise SystemExit("\nInput ended before setup finished. Nothing was changed after this point. Run setup again.")


def ask(label, default=None, secret=False):
    suffix = f" [{default}]" if default else ""
    while True:
        v = read(f"{label}{suffix}: ", secret)
        if v:
            return v
        if default is not None:
            return default


def settings_module():
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import settings
    return settings


def load_settings():
    return json.load(open(SETTINGS, encoding="utf-8")) if os.path.exists(SETTINGS) else {}


def save_settings(updates):
    data = load_settings()
    data.update(updates)
    tmp = SETTINGS + ".tmp"
    json.dump(data, open(tmp, "w", encoding="utf-8"), indent=2)
    os.replace(tmp, SETTINGS)
    return data


def choose_role(a):
    if "role_family" in a:
        return
    S = settings_module()
    options = list(S.PRESETS) + ["something else"]
    say("")
    say("What kind of roles are you looking for? The first three come with ready-made title filters and job lists. Anything else works too.")
    for i, n in enumerate(options, 1):
        say(f"  {i}. {n}")
    while True:
        pick = read("Choose a number: ")
        if pick.isdigit() and 1 <= int(pick) <= len(options):
            break
    name = options[int(pick) - 1]
    if name != "something else":
        a["role_family"] = name
        a["role_title"] = S.PRESETS[name]["role_title"]
        return
    a["role_family"] = ask("Name of the field (for example UX design)")
    a["role_title"] = ask("Typical job title, singular (for example UX designer)")
    a["role_keywords"] = ask("Words that must appear in a job title, comma separated (for example ux designer, product designer)")


def collect(given):
    a = dict(given)
    say("Answer each question and press Enter. A value in [brackets] is used if you just press Enter. Everything can be changed later in settings.json.")
    choose_role(a)
    for key, label, default in FIELDS:
        if key in a:
            continue
        a[key] = ask(label, default)
    for key, label in LISTS:
        if key in a:
            continue
        say("")
        say(label)
        items = []
        while True:
            v = read("  > ")
            if not v:
                break
            items.append(v)
        a[key] = items
    if "voice" not in a:
        say("")
        say("Paste two or three sentences you wrote yourself, so drafts sound like you (blank to skip).")
        a["voice"] = read("  > ")
    if "custom_sources" not in a:
        say("")
        say("Extra job lists (optional). Paste the git URL of a public GitHub repo whose README holds a table of roles, one per line (blank line to finish).")
        items = []
        while True:
            v = read("  > ")
            if not v:
                break
            items.append(v)
        a["custom_sources"] = items
    return a


def role_settings(a):
    S = settings_module()
    preset = S.PRESETS.get(a["role_family"])
    if preset:
        data = dict(preset)
    else:
        words = [w.strip().lower() for w in a.get("role_keywords", a["role_title"]).split(",") if w.strip()]
        data = {"role_family": a["role_family"], "role_title": a["role_title"],
                "titles_include": r"\b(" + "|".join(re.escape(w) for w in words) + r")\b", "titles_exclude": S.EXCLUDE_BASE,
                "simplify_section": a["role_family"].title(), "lca_titles": "|".join(re.escape(w) for w in words),
                "lead_title": a["role_title"] + " lead", "team_titles": "|".join(re.escape(w) for w in words),
                "focus_areas": [], "sources": [S.SIMPLIFY]}
        say("")
        say("No ready-made job list exists for this field. The finder will use the list above plus your target companies' career pages.")
        say("If you know a public GitHub list for your field, add it under sources in settings.json.")
    blob = " ".join([a["role_title"], a.get("role_keywords", ""), data["titles_include"]]).lower()
    data["contact_skip_titles"] = "|".join(x for x in S.DEFAULTS["contact_skip_titles"].split("|") if re.sub(r"[\\]b|[\\]", "", x).strip() not in blob)
    for url in a.get("custom_sources") or []:
        name = re.sub(r"[^a-z0-9]+", "-", url.rstrip("/").removesuffix(".git").split("/")[-1].lower()).strip("-") or "custom"
        if url.startswith("https://") and all(s["name"] != name for s in data["sources"]):
            data["sources"] = data["sources"] + [{"name": name, "url": url, "kind": "markdown", "file": "README.md"}]
    return data


def intro(a):
    if a.get("intro_line"):
        return a["intro_line"]
    school = a.get("school_short") or a.get("school")
    if school and a.get("grad"):
        return f"{school} student graduating {a['grad']}"
    if school:
        return f"{school} graduate"
    return ""


def build_settings(a):
    grad_year = (re.findall(r"\b(20\d\d)\b", a.get("grad", "")) or [""])[-1]
    degree_line = " | ".join(x for x in (a.get("degree", ""), f"Expected {a['grad']}" if a.get("grad") else "") if x)
    data = role_settings(a)
    data.update({
        "first_name": a["first"], "last_name": a["last"], "pronouns": a.get("pronouns", "they"),
        "apps_email": a.get("apps_email", "").lower(), "outreach_email": a.get("outreach_email", "").lower(), "outreach_connector": "",
        "phone": a.get("phone", ""), "linkedin": ("linkedin.com/in/" + a["linkedin_slug"].strip("/")) if a.get("linkedin_slug") else "",
        "school": a.get("school", ""), "school_short": a.get("school_short", ""), "school_domain": a.get("school_domain", "").lower(),
        "grad_year": grad_year, "intro_line": intro(a), "title_line": a.get("title_line", ""), "degree_line": degree_line,
        "brand_color": a.get("brand_color", "#1F4E79"), "timezone": a.get("timezone", "America/New_York"),
        "vault_path": a.get("vault_path", "~/JobSearch"),
        "past_employers": names(a.get("past_employers")), "affiliations": names(a.get("affiliations")), "company_aliases": {},
        "level_label": a.get("level_label") or "new grad or early career",
        "top_cities": names(a.get("top_cities")) or ["Remote"],
        "pay_tier_high": num(a.get("pay_high"), 120000), "pay_tier_mid": num(a.get("pay_mid"), 90000),
        "pay_floor": 60000, "pay_ceiling": 400000,
        "apollo_daily_credits": num(a.get("apollo_credits")), "firecrawl_monthly_credits": num(a.get("firecrawl_credits")),
        "outreach_enabled": False,
        "daily_email_ceiling": num(a.get("daily_ceiling"), 10), "company_day_cap": num(a.get("company_cap"), 2),
        "run_time": hhmm(a.get("run_time"), "06:00"), "send_start": hhmm(a.get("send_start"), "08:00"), "send_end": hhmm(a.get("send_end"), "13:00"),
        "affiliation_check": bool(names(a.get("affiliations"))), "auto_queue": False, "split_first_emails": False,
        "season_start": (datetime.date.today() - datetime.timedelta(days=120)).isoformat(),
    })
    if data["pay_tier_mid"] >= data["pay_tier_high"]:
        data["pay_tier_mid"] = int(data["pay_tier_high"] * 0.75)
    return data


def write_profile(a):
    src, dst = os.path.join(ROOT, "profile.example.md"), os.path.join(ROOT, "profile.md")
    if os.path.exists(dst) or not os.path.exists(src):
        return
    t = open(src, encoding="utf-8").read()
    t = t.split("\n## Basics", 1)
    t = f"# {a['first']} {a['last']}\n\nSource of truth for every email: this file plus resume.pdf. The agent never states a fact that is not here.\n\n## Basics" + t[1]
    school = ", ".join(x for x in (a.get("degree"), a.get("school"), a.get("grad")) if x)
    t = t.replace("- Degree, school and graduation date: FILL IN (or delete this line)\n", f"- Degree, school and graduation date: {school}\n" if school else "")
    t = t.replace("- GPA: FILL IN (optional)\n", "")
    t = t.replace("- Looking for: FILL IN", f"- Looking for: {a.get('level_label') or 'entry-level'} {a['role_family']} roles")
    for key, marker in (("experience", "- FILL IN: each internship"), ("projects", "- FILL IN: one to three projects"), ("leadership", "- FILL IN: clubs"), ("avoid", "- FILL IN: anything you never")):
        items = a.get(key) or []
        if items:
            block = "\n".join("- " + x for x in items)
            t = re.sub(r"(?m)^" + re.escape(marker) + r".*$", lambda m: block, t, count=1)
    voice = (a.get("voice") or "").strip()
    t = re.sub(r"(?m)^- FILL IN \(optional\): two or three sentences.*$", lambda m: voice if voice else "- (none given)", t, count=1)
    open(dst, "w", encoding="utf-8").write(t)
    say("Wrote profile.md. Replace any FILL IN that is left with real facts.")


def write_lists(a):
    tc = os.path.join(ROOT, "target_companies.txt")
    if not os.path.exists(tc):
        open(tc, "w", encoding="utf-8").write("".join(n + "\n" for n in names(a.get("target_companies"))))
    sup = os.path.join(ROOT, "suppression.csv")
    if not os.path.exists(sup):
        day = datetime.date.today().isoformat()
        rows = ["email,name,company,reason,date_added"] + [f',,"{c}",blocked at setup,{day}' for c in names(a.get("blocked_companies"))]
        open(sup, "w", encoding="utf-8", newline="").write("\n".join(rows) + "\n")


def place_resume(a):
    src = os.path.expanduser((a.get("resume") or "").strip().strip('"'))
    dst = os.path.join(ROOT, "resume.pdf")
    if src and os.path.isfile(src) and not os.path.exists(dst):
        shutil.copy(src, dst)
        say("Copied your resume to resume.pdf.")
    elif not os.path.exists(dst):
        say("No resume.pdf yet. Copy your resume into this folder as resume.pdf before you turn outreach on.")


def pronouns(p):
    p = (p or "they").lower()
    if p.startswith("he"):
        return "he", "him", "his", "himself"
    if p.startswith("she"):
        return "she", "her", "her", "herself"
    return "they", "them", "their", "themself"


def vault_pairs(s):
    subj, obj, poss, refl = pronouns(s.get("pronouns"))
    vault = os.path.expanduser(s["vault_path"]).replace("\\", "/")
    employers = " and ".join(s["past_employers"]) or "the past employers in settings.json (none listed)"
    org = (s["affiliations"] or ["an organization I belong to (none listed)"])[0]
    school = s["school"] or "my school"
    short = s["school_short"] or school
    return [
        ("myapps@gmail.com", s["apps_email"] or "the applications account (not set)"),
        ("myoutreach@gmail.com", s["outreach_email"] or "the outreach account (not set)"),
        ("myapps@", s["apps_email"] or "the applications account"),
        ("myoutreach@", s["outreach_email"] or "the outreach account"),
        ("myapps", "the applications account"),
        ("student.youruniversity.edu", "student." + (s["school_domain"] or "example.edu")),
        ("youruniversity.edu", s["school_domain"] or "example.edu"),
        ("SCHOOLDESC", s["intro_line"] or "See profile.md for who I am"),
        ("LEVELLABEL", s["level_label"]),
        ("Your University", school),
        ("YourU", short),
        ("ROLEFAMILY", s["role_family"]),
        ("ROLETITLE", s["role_title"]),
        ("TEAMLEAD", s["lead_title"]),
        ("PSUBJ", subj), ("POBJ", obj), ("PPOSS", poss), ("PREFL", refl),
        ("Firstname", s["first_name"]),
        ("Lastname", s["last_name"]),
        ("YOUREMPLOYERS", employers),
        ("Your Org", org),
        ("SECONDCONNECTOR", s.get("outreach_connector") or "SECONDCONNECTOR"),
        ("com.USERNAME.", "com." + (re.sub(r"[^a-z0-9]", "", os.path.basename(HOME).lower()) or "user") + "."),
        ("$HOME/JobSearch", vault), ("%USERPROFILE%\\JobSearch", vault), ("~/JobSearch", vault),
        ("vault=JobSearch", "vault=" + (os.path.basename(vault.rstrip("/")) or "JobSearch")),
        ("$HOME/recruiter-agent", ROOT.replace("\\", "/")),
    ]


VAULT_DIRS = ("Companies", "Contacts", "Applications", "Runs", "Interview Prep", "Roles/Archive/Applied", "Roles/Archive/Closed")


def vault_usable(vault_path):
    vault = os.path.expanduser(vault_path)
    if not os.path.isdir(vault):
        return not os.path.exists(vault)
    names = [n for n in os.listdir(vault) if n not in (".DS_Store", "Thumbs.db", "desktop.ini")]
    return not names or os.path.exists(os.path.join(vault, "Agent", "Instructions.md"))


def install_vault(s):
    vault = os.path.expanduser(s["vault_path"])
    src = os.path.join(ROOT, "vault-template")
    if os.path.isdir(vault) and os.listdir(vault):
        say(f"Vault folder {vault} already has files; leaving it alone.")
    else:
        shutil.copytree(src, vault, dirs_exist_ok=True)
        pairs = vault_pairs(s)
        for d, _, files in os.walk(vault):
            for f in files:
                if f.endswith((".md", ".base")):
                    p = os.path.join(d, f)
                    t = open(p, encoding="utf-8").read()
                    t2 = t
                    for old, new in pairs:
                        t2 = t2.replace(old, new)
                    if t2 != t:
                        open(p, "w", encoding="utf-8").write(t2)
        say(f"Created your vault at {vault}")
    for d in VAULT_DIRS:
        os.makedirs(os.path.join(vault, *d.split("/")), exist_ok=True)


def run(cmd, **kw):
    exe = shutil.which(cmd[0])
    if exe:
        cmd = [exe] + list(cmd[1:])
    try:
        return subprocess.run(cmd, capture_output=True, text=True, **kw)
    except OSError as e:
        return subprocess.CompletedProcess(cmd, 127, "", str(e))


def need(tool, hint, required=True):
    if shutil.which(tool):
        return True
    say(f"{'MISSING' if required else 'NOT FOUND (optional for the role finder)'}: {tool}. {hint}")
    return not required


def preflight():
    ok = sys.version_info >= (3, 10)
    if not ok:
        say("MISSING: Python 3.10 or newer.")
    ok &= need("git", "Install Git (https://git-scm.com/downloads).")
    need("node", "Install Node.js LTS from https://nodejs.org (needed for the Firecrawl and browser tools).", required=False)
    need("claude", "Install Claude Code (https://claude.com/claude-code), then open a new terminal (needed for the daily run, tracker and outreach).", required=False)
    return ok


def install_requirements():
    req = os.path.join(ROOT, "requirements.txt")
    r = run([sys.executable, "-m", "pip", "install", "-q", "-r", req])
    if r.returncode and "externally-managed" in r.stderr:
        r = run([sys.executable, "-m", "pip", "install", "-q", "--break-system-packages", "-r", req])
    if r.returncode:
        say("pip install failed:\n" + r.stderr[-600:])
        return False
    return True


def install_obsidian_skills():
    dest = os.path.join(HOME, ".claude", "skills")
    os.makedirs(dest, exist_ok=True)
    tmp = tempfile.mkdtemp()
    r = run(["git", "clone", "--depth", "1", "https://github.com/kepano/obsidian-skills", os.path.join(tmp, "s")])
    skills = os.path.join(tmp, "s", "skills")
    if r.returncode or not os.path.isdir(skills):
        say("Could not download the Obsidian note skills (github.com/kepano/obsidian-skills). The daily run needs them to write notes: " + (r.stderr or "unexpected layout")[-200:])
        return
    for name in os.listdir(skills):
        shutil.copytree(os.path.join(skills, name), os.path.join(dest, name), dirs_exist_ok=True)
    say("Installed the Obsidian note skills into " + dest)
    shutil.rmtree(tmp, ignore_errors=True)


def firecrawl_ok(key):
    req = urllib.request.Request("https://api.firecrawl.dev/v2/team/credit-usage", headers={"Authorization": "Bearer " + key, "User-Agent": "job-search-agent-setup"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read().decode("utf-8", "replace") or "{}")
        left = (data.get("data") or {}).get("remainingCredits", (data.get("data") or {}).get("remaining_credits"))
        say("Firecrawl key works" + (f" ({left} credits left)." if left is not None else "."))
        return True
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            say("Firecrawl rejected that key (it looks wrong or expired). Copy it again from https://www.firecrawl.dev/app/api-keys.")
            return False
        say(f"Could not check the Firecrawl key (HTTP {e.code}); saving it anyway. Run {PY} run.py doctor later.")
        return True
    except Exception as e:
        say(f"Could not reach Firecrawl to check the key ({type(e).__name__}); saving it anyway.")
        return True


def mcp_add(name, args, env=None):
    cmd = ["claude", "mcp", "add", "--scope", "user", name]
    for k, v in (env or {}).items():
        cmd += ["-e", f"{k}={v}"]
    cmd += ["--"] + (["cmd", "/c"] if WIN else []) + args
    r = run(cmd)
    text = (r.stdout + r.stderr).strip()
    if r.returncode and "already exists" not in text:
        say(f"Could not add the {name} tool to Claude Code: {text[-300:]}")
    else:
        say(f"Claude Code tool ready: {name}")


def setup_mcp():
    if not shutil.which("claude"):
        say("Claude Code is not installed, so the Firecrawl and browser tools were not added. Install it and run this setup again.")
        return
    say("")
    say("Firecrawl reads company career pages. The key is stored in Claude Code's own settings, never in this folder.")
    for attempt in range(3):
        key = ask("Firecrawl API key (press Enter to skip)", "", secret=True)
        if not key:
            say("Skipped Firecrawl. Career-page discovery and outreach research stay off until you add it by running this setup again.")
            break
        if firecrawl_ok(key):
            mcp_add("firecrawl", ["npx", "-y", "firecrawl-mcp"], {"FIRECRAWL_API_KEY": key})
            break
    mcp_add("chrome-devtools", ["npx", "-y", "chrome-devtools-mcp@latest"])


def store_secret(account, password):
    if MAC:
        return run(["security", "add-generic-password", "-U", "-s", SERVICE, "-a", account, "-w", password]).returncode == 0
    try:
        import keyring
        keyring.set_password(SERVICE, account, password)
        return True
    except Exception as e:
        say(f"Could not store the password in the system credential store: {e}")
        return False


def imap_ok(account, password):
    try:
        m = imaplib.IMAP4_SSL("imap.gmail.com", timeout=30)
        m.login(account, password)
        m.logout()
        return True
    except Exception as e:
        say(f"Gmail did not accept that for {account}: {e}")
        say("Use a 16-character app password (https://myaccount.google.com/apppasswords), not your normal password. 2-Step Verification must be on.")
        return False


def setup_passwords(s):
    accounts = [x for x in (s.get("apps_email"), s.get("outreach_email")) if x]
    if not accounts:
        return
    say("")
    say("Gmail app passwords. They let the label job read your inbox and the send job send the emails you queue. They are stored in your system credential store, never in this folder.")
    for acct in accounts:
        for attempt in range(3):
            pw = ask(f"App password for {acct} (press Enter to skip)", "", secret=True).replace(" ", "")
            if not pw:
                say(f"Skipped {acct}. Add it later with: {PY} setup.py --passwords")
                break
            if imap_ok(acct, pw):
                if store_secret(acct, pw):
                    say(f"Stored the app password for {acct}.")
                break
        else:
            say(f"Skipped {acct} after 3 tries. Add it later with: {PY} setup.py --passwords")


def connector_step(given=None):
    s = load_settings()
    if not s.get("outreach_email") and not given:
        return
    cid = given
    if not cid:
        r = run(["claude", "mcp", "list"])
        found = sorted(set(re.findall(r"Gmail_([0-9a-f]{6,})", r.stdout + r.stderr)))
        cid = found[0] if len(found) == 1 else ""
        if len(found) > 1:
            say("More than one extra Gmail connector is connected: " + ", ".join(found))
    if not cid:
        say("")
        say("The second Gmail connector id is not set yet. Connect both Gmail accounts in claude.ai (Settings, Connectors),")
        say(f"run 'claude mcp list', find the entry named like 'claude.ai Gmail_1a2b3c4d', then run: {PY} setup.py --connector 1a2b3c4d")
        return
    s = save_settings({"outreach_connector": cid})
    vault = os.path.expanduser(s.get("vault_path") or "~/JobSearch")
    p = os.path.join(vault, "Agent", "Instructions.md")
    if os.path.exists(p):
        t = open(p, encoding="utf-8").read()
        if "SECONDCONNECTOR" in t:
            open(p, "w", encoding="utf-8").write(t.replace("SECONDCONNECTOR", cid))
    say(f"Second Gmail connector id set to {cid}.")


def connectors_report():
    if not shutil.which("claude"):
        return
    low = (lambda r: (r.stdout + r.stderr).lower())(run(["claude", "mcp", "list"]))
    for word, label in (("gmail", "Gmail"), ("calendar", "Google Calendar"), ("apollo", "Apollo")):
        say(f"{label} connector: " + ("found" if word in low else "not connected (connect it in claude.ai, Settings, Connectors, if you want that feature)"))


def ps_quote(s):
    return "'" + s.replace("'", "''") + "'"


def schedule_windows():
    pyw = sys.executable.replace("python.exe", "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    daily = os.path.join(ROOT, "scripts", "daily.py")
    send = os.path.join(ROOT, "scripts", "send_due.py")
    label = os.path.join(ROOT, "scripts", "action_label.py")
    script = f"""
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 5)
$a1 = New-ScheduledTaskAction -Execute {ps_quote(pyw)} -Argument {ps_quote('-X utf8 "' + daily + '" scheduler')} -WorkingDirectory {ps_quote(ROOT)}
$t1 = New-ScheduledTaskTrigger -AtLogOn
$t2 = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 30) -RepetitionDuration (New-TimeSpan -Days 3650)
Register-ScheduledTask -TaskName 'JobSearchAgentDaily' -Action $a1 -Trigger $t1,$t2 -Settings $s -Force | Out-Null
$a2 = New-ScheduledTaskAction -Execute {ps_quote(pyw)} -Argument {ps_quote('-X utf8 "' + send + '"')} -WorkingDirectory {ps_quote(ROOT)}
$t3 = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
$s2 = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName 'JobSearchAgentSend' -Action $a2 -Trigger $t3 -Settings $s2 -Force | Out-Null
$a3 = New-ScheduledTaskAction -Execute {ps_quote(pyw)} -Argument {ps_quote('-X utf8 "' + label + '" light')} -WorkingDirectory {ps_quote(ROOT)}
$t4 = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 30) -RepetitionDuration (New-TimeSpan -Days 3650)
Register-ScheduledTask -TaskName 'JobSearchAgentLabel' -Action $a3 -Trigger $t4 -Settings $s2 -Force | Out-Null
"""
    r = run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script])
    if r.returncode:
        say("Could not create the scheduled tasks:\n" + (r.stdout + r.stderr)[-500:])
    else:
        say("Created scheduled tasks JobSearchAgentDaily (at logon and every 30 minutes; a guard allows one run a day from run_time), JobSearchAgentSend (every 5 minutes) and JobSearchAgentLabel (every 30 minutes).")


def unschedule_windows():
    for n in ("JobSearchAgentDaily", "JobSearchAgentSend", "JobSearchAgentLabel"):
        r = run(["powershell", "-NoProfile", "-Command", f"Unregister-ScheduledTask -TaskName '{n}' -Confirm:$false"])
        say(f"Removed {n}" if r.returncode == 0 else f"{n} was not scheduled")


def tool_dirs():
    dirs = []
    for t in ("python3", "node", "npx", "claude", "git"):
        w = shutil.which(t)
        if w and os.path.dirname(w) not in dirs:
            dirs.append(os.path.dirname(w))
    return dirs


def full_path():
    base = [os.path.join(HOME, ".local", "bin"), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    out = []
    for d in tool_dirs() + base:
        if d not in out:
            out.append(d)
    return ":".join(out)


def plist(label, args, interval=None, hour=None, minute=0, at_load=False):
    parts = "".join(f"<string>{x}</string>" for x in args)
    extra = ""
    if interval:
        extra += f"<key>StartInterval</key><integer>{interval}</integer>"
    if hour is not None:
        extra += f"<key>StartCalendarInterval</key><dict><key>Hour</key><integer>{hour}</integer><key>Minute</key><integer>{minute}</integer></dict>"
    if at_load:
        extra += "<key>RunAtLoad</key><true/>"
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            f'<plist version="1.0"><dict><key>Label</key><string>{label}</string><key>ProgramArguments</key><array>{parts}</array>'
            f'<key>WorkingDirectory</key><string>{ROOT}</string>{extra}'
            f'<key>EnvironmentVariables</key><dict><key>PATH</key><string>{full_path()}</string></dict>'
            f'<key>StandardOutPath</key><string>{ROOT}/logs/launchd.out</string><key>StandardErrorPath</key><string>{ROOT}/logs/launchd.err</string></dict></plist>\n')


def mac_labels():
    user = re.sub(r"[^a-z0-9]", "", os.path.basename(HOME).lower()) or "user"
    return [f"com.{user}.recruiter-agent", f"com.{user}.recruiter-send", f"com.{user}.recruiter-label"]


def schedule_mac(s):
    agents = os.path.join(HOME, "Library", "LaunchAgents")
    os.makedirs(agents, exist_ok=True)
    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
    py = shutil.which("python3") or sys.executable
    hour, minute = (int(x) for x in hhmm(s.get("run_time"), "06:00").split(":"))
    daily, send, label = mac_labels()
    jobs = [
        (daily, ["/bin/zsh", os.path.join(ROOT, "scripts", "daily.sh"), "launchd"], dict(interval=1800, hour=hour, minute=minute, at_load=True)),
        (send, [py, os.path.join(ROOT, "scripts", "send_due.py")], dict(interval=300)),
        (label, [py, os.path.join(ROOT, "scripts", "action_label.py"), "light"], dict(interval=1800)),
    ]
    uid = str(os.getuid())
    for name, args, kw in jobs:
        p = os.path.join(agents, name + ".plist")
        open(p, "w", encoding="utf-8").write(plist(name, args, **kw))
        run(["launchctl", "bootout", f"gui/{uid}/{name}"])
        r = run(["launchctl", "bootstrap", f"gui/{uid}", p])
        say(f"Loaded {name}" if r.returncode == 0 else f"Could not load {name}: {(r.stderr or r.stdout).strip()}")


def unschedule_mac():
    uid = str(os.getuid())
    for name in mac_labels():
        run(["launchctl", "bootout", f"gui/{uid}/{name}"])
        p = os.path.join(HOME, "Library", "LaunchAgents", name + ".plist")
        if os.path.exists(p):
            os.remove(p)
        say(f"Removed {name}")


def install_schedule(s):
    if not shutil.which("claude"):
        say("Claude Code is not installed, so there is nothing for a schedule to run yet.")
        return
    if WIN:
        schedule_windows()
    elif MAC:
        schedule_mac(s)
    else:
        say("Scheduling is only set up for macOS and Windows. Run the daily script yourself.")


def remove_schedule():
    if WIN:
        unschedule_windows()
    elif MAC:
        unschedule_mac()


def update():
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        say("This folder is not a git clone, so it cannot update itself. Download the new version and copy settings.json, profile.md, resume.pdf, target_companies.txt, your CSV files and the data folder into it.")
        return
    r = run(["git", "pull", "--ff-only"], cwd=ROOT)
    say((r.stdout + r.stderr).strip()[-400:])
    if r.returncode:
        say("Update stopped. If you changed files that the repo tracks, save your changes elsewhere, run 'git checkout .', and update again.")
        return
    install_requirements()
    say(f"Updated. Your settings.json, profile.md, resume, lists, data and vault were not touched. If vault-template/Agent/Instructions.md changed, copy the parts you want into your vault. Run: {PY} run.py doctor")


def finish_message(s):
    say("")
    say("Setup finished. Outreach is OFF and nothing is scheduled.")
    say(f"1. Try the role finder:   {PY} run.py roles   then   {PY} run.py vault")
    say(f"2. Check what is missing: {PY} run.py doctor")
    say(f"3. Open the vault folder in Obsidian if you like: {os.path.expanduser(s['vault_path'])}")
    say(f"4. When you want the daily run, the tracker and the digest: {PY} setup.py --schedule")
    say("5. Outreach stays off until you set outreach_enabled to true in settings.json. Read README.md, 'Turning outreach on', first.")


def main(argv):
    flags = set(a for a in argv if a.startswith("--") and "=" not in a)
    opts = dict(a[2:].split("=", 1) for a in argv if a.startswith("--") and "=" in a)
    if "--connector" in argv:
        connector_step(argv[argv.index("--connector") + 1])
        return
    if "--passwords" in flags:
        setup_passwords(load_settings())
        return
    if "--schedule" in flags:
        install_schedule(load_settings())
        return
    if "--unschedule" in flags:
        remove_schedule()
        return
    if "--update" in flags:
        update()
        return
    system = "--no-system" not in flags
    if system and not preflight():
        say(f"Fix the items marked MISSING, then run {PY} setup.py again.")
        return
    if os.path.exists(SETTINGS) and "--reconfigure" not in flags:
        s = load_settings()
        say("settings.json already exists, so the questions are skipped. Edit settings.json to change an answer, or run with --reconfigure to answer again (your current settings.json is kept as settings.backup.json).")
    else:
        if os.path.exists(SETTINGS):
            shutil.copy(SETTINGS, os.path.join(ROOT, "settings.backup.json"))
        given = json.load(open(opts["answers"], encoding="utf-8")) if "answers" in opts else {}
        a = collect(given)
        built = build_settings(a)
        if not vault_usable(built["vault_path"]):
            say(f"The notes folder {os.path.expanduser(built['vault_path'])} already holds other files. This tool rewrites links in every note of its folder, so it needs a folder of its own. Nothing was saved. Run setup again and give a new or empty folder.")
            return
        s = save_settings(built)
        say("Wrote settings.json.")
        write_profile(a)
        write_lists(a)
        place_resume(a)
    for d in ("data", "logs"):
        os.makedirs(os.path.join(ROOT, d), exist_ok=True)
    install_vault(s)
    if not system:
        say("Skipped system steps (--no-system).")
        return
    if not install_requirements():
        return
    if shutil.which("claude"):
        install_obsidian_skills()
    setup_mcp()
    setup_passwords(s)
    connector_step()
    connectors_report()
    r = run([sys.executable, os.path.join(ROOT, "run.py"), "test"], cwd=ROOT)
    say((r.stdout + r.stderr).strip()[-400:])
    finish_message(s)


if __name__ == "__main__":
    main(sys.argv[1:])
