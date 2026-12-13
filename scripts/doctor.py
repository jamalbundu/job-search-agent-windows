import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.chdir(ROOT)
WIN = sys.platform == "win32"
MAC = sys.platform == "darwin"
rows = []


def add(ok, name, fix=""):
    rows.append((ok, name, fix))


def out(cmd):
    exe = shutil.which(cmd[0])
    if exe:
        cmd = [exe] + list(cmd[1:])
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout + r.stderr
    except Exception as e:
        return 1, str(e)


def tools():
    add(sys.version_info >= (3, 10), "Python 3.10 or newer", "Install Python 3.10+ and rerun with it")
    for t, hint in (("git", "Install Git"), ("node", "Install Node.js LTS"), ("claude", "Install Claude Code: npm install -g @anthropic-ai/claude-code")):
        add(bool(shutil.which(t)), t, hint)


def connectors():
    if not shutil.which("claude"):
        return
    code, text = out(["claude", "mcp", "list"])
    low = text.lower()
    add("firecrawl" in low, "Firecrawl tool added", "Run python setup.py again and enter your Firecrawl key, or: claude mcp add --scope user firecrawl -e FIRECRAWL_API_KEY=... -- npx -y firecrawl-mcp")
    add("chrome-devtools" in low, "Chrome DevTools tool added (optional; outreach alumni search uses it first, then Claude in Chrome)", "claude mcp add --scope user chrome-devtools -- npx -y chrome-devtools-mcp@latest")
    gm = set(re.findall(r"gmail(?:_[0-9a-f]+)?", low))
    add(len(gm) >= 2, "Two Gmail connectors in claude.ai (skip if you only use the role finder)", "claude.ai, Settings, Connectors: connect Gmail twice, once per account, then python setup.py --connector <id>")
    add("apollo" in low, "Apollo connector in claude.ai (outreach only)", "claude.ai, Settings, Connectors: connect Apollo. Skip this if you only use the role finder or tracker")
    add("calendar" in low, "Google Calendar connector (optional)", "Connect Google Calendar in claude.ai if you want interviews on your calendar")


def accounts():
    try:
        import mailer
    except Exception as e:
        add(False, "mail module loads", repr(e))
        return
    if not mailer.ACCOUNTS:
        add(True, "No Gmail account set (fine for the role finder; the tracker needs apps_email and outreach needs outreach_email in settings.json)")
    for a in mailer.ACCOUNTS:
        try:
            mailer.password(a)
            add(True, f"Gmail app password stored for {a} (skip if you only use the role finder)")
        except Exception:
            add(False, f"Gmail app password stored for {a} (skip if you only use the role finder)", "python setup.py --passwords")


def files():
    add(os.path.exists("settings.json"), "Setup has run (settings.json exists)", "python setup.py")
    add(os.path.exists(".claude/settings.json") and os.path.exists(".claude/hooks/guard.py"), "Safety hook present (.claude/settings.json and .claude/hooks/guard.py)", "Restore both files from the repo: git checkout .claude")
    add(os.path.exists("resume.pdf"), "resume.pdf in this folder (needed for outreach only)", "Copy your resume here as resume.pdf")
    fill = 0
    if os.path.exists("profile.md"):
        fill = open("profile.md", encoding="utf-8").read().count("FILL IN")
    add(os.path.exists("profile.md") and fill == 0, f"profile.md complete ({fill} FILL IN left)", "Open profile.md and replace every FILL IN with real facts (needed for outreach only)")
    import me
    add(os.path.isdir(me.VAULT), f"Vault folder at {me.VAULT}", "python setup.py creates it")
    tc = os.path.exists("target_companies.txt") and any(l.strip() and not l.startswith("#") for l in open("target_companies.txt", encoding="utf-8"))
    add(tc, "Target companies listed (optional)", "Add company names to target_companies.txt, one per line")


def settings_check():
    try:
        import settings
        add(True, "settings.json loads")
    except Exception as e:
        add(False, "settings.json loads", repr(e))
        return
    for key in ("titles_include", "titles_exclude"):
        try:
            re.compile(settings.get(key))
            add(True, f"{key} is a valid pattern")
        except Exception as e:
            add(False, f"{key} is a valid pattern", repr(e))
    srcs = settings.get("sources")
    add(bool(srcs), "At least one job source", "Add a source to settings.json")
    for s in srcs or []:
        ok = s.get("kind") in ("simplify", "markdown") and s.get("url") and (s["kind"] != "markdown" or s.get("file"))
        add(bool(ok), f"Job source {s.get('name', '?')} is complete", "Each source needs name, url, kind, and file for markdown")
    add(bool(settings.get("top_cities")), "Top cities set", "Set top_cities in settings.json")
    add(bool(settings.get("role_title")), "Role set (role_family, role_title, titles_include)", "Run python setup.py")
    add(True, "Outreach is " + ("ON" if settings.get("outreach_enabled") else "off (outreach_enabled is false)"))
    add(settings.get("pay_tier_high") > settings.get("pay_tier_mid"), "Pay tiers in order (high above mid)", "Fix pay_tier_high and pay_tier_mid")
    add(settings.get("daily_email_ceiling") >= settings.get("company_day_cap"), "Daily email limit at least the per-company limit", "Fix daily_email_ceiling and company_day_cap")


def scheduler_path():
    if not MAC:
        return
    import glob
    for p in glob.glob(os.path.expanduser("~/Library/LaunchAgents/com.*.recruiter-agent.plist")):
        m = re.search(r"<key>PATH</key><string>([^<]*)</string>", open(p, encoding="utf-8").read())
        if not m:
            continue
        for t in ("python3", "node", "npx", "claude", "git"):
            add(bool(shutil.which(t, path=m.group(1))), f"Scheduled job can find {t}", "Run python3 setup.py --schedule again to refresh the scheduled jobs")


def scheduler():
    scheduler_path()
    if WIN:
        code, text = out(["schtasks", "/query", "/tn", "JobSearchAgentDaily"])
        add(code == 0, "Daily task scheduled (optional)", "python setup.py --schedule (optional: only if you want the daily run)")
        code, text = out(["schtasks", "/query", "/tn", "JobSearchAgentSend"])
        add(code == 0, "Send task scheduled (optional)", "python setup.py --schedule")
        code, text = out(["schtasks", "/query", "/tn", "JobSearchAgentLabel"])
        add(code == 0, "Label task scheduled (optional)", "python setup.py --schedule")
    elif MAC:
        code, text = out(["launchctl", "list"])
        add("recruiter-agent" in text, "Daily job scheduled (optional)", "python3 setup.py --schedule")
        add("recruiter-send" in text, "Send job scheduled (optional)", "python3 setup.py --schedule")
        add("recruiter-label" in text, "Label job scheduled (optional)", "python3 setup.py --schedule")


def main():
    tools()
    connectors()
    accounts()
    files()
    settings_check()
    scheduler()
    bad = 0
    for ok, name, fix in rows:
        print(("OK    " if ok else "FIX   ") + name)
        if not ok:
            bad += 1
            print("      " + fix)
    print()
    print("All good." if not bad else f"{bad} item(s) to fix. Items marked optional can be skipped.")


if __name__ == "__main__":
    main()
