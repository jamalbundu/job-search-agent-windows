import datetime
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
os.environ["PYTHONUTF8"] = "1"
os.environ["PYTHONIOENCODING"] = "utf-8"
PY = sys.executable.replace("pythonw.exe", "python.exe")
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import me
VAULT = me.VAULT.replace("\\", "/")
G1 = "mcp__claude_ai_Gmail__"
G2 = "mcp__claude_ai_Gmail_" + me.CONNECTOR + "__"
SCREEN = ["mcp__chrome-devtools", "mcp__claude-in-chrome", "mcp__playwright", "mcp__computer-use"]
READ_BOTH = [G1 + "search_threads", G1 + "get_thread", G1 + "get_message", G2 + "search_threads", G2 + "get_thread", G2 + "get_message",
             G2 + "list_drafts", G2 + "get_draft"]


def tools_for(phase):
    if phase == "draft":
        return int(__import__("settings").get("draft_budget_usd")), (["Read", "Glob", "Grep", "Skill", "ToolSearch", "WebSearch", "WebFetch", f"Edit(./data/**)", f"Edit({VAULT}/**)",
                      "Bash(python run.py:*)", "Bash(ls:*)", "Bash(cat:*)"] + READ_BOTH +
                     [G2 + "create_draft", G2 + "send_message", G1 + "create_draft", G1 + "update_draft", G1 + "list_drafts",
                      "mcp__claude_ai_Google_Calendar__create_event", "mcp__claude_ai_Google_Calendar__list_events",
                      "mcp__claude_ai_Apollo_io__apollo_mixed_people_api_search", "mcp__claude_ai_Apollo_io__apollo_users_api_profile",
                      "mcp__claude_ai_Apollo_io__apollo_people_bulk_match", "mcp__claude_ai_Apollo_io__apollo_email_validation_validate",
                      "mcp__claude_ai_Apollo_io__apollo_webhook_result_show", "mcp__firecrawl__firecrawl_scrape",
                      "mcp__firecrawl__firecrawl_search", "mcp__firecrawl__firecrawl_credit_usage"] + SCREEN)
    if phase == "alumni":
        return 30, ["Read", "ToolSearch", "Edit(./data/alumni_candidates.json)", f"Edit({VAULT}/Companies/**)", "Bash(python run.py:*)",
                    "mcp__claude_ai_Apollo_io__apollo_mixed_people_api_search"] + SCREEN
    if phase == "digest":
        return 30, ["Read", "ToolSearch", "Edit(./data/**)", "Bash(python run.py digest)", "Bash(python run.py vault)",
                    "Bash(python run.py digest-sent)", "Bash(python run.py note:*)", G2 + "list_drafts", G2 + "send_message"]
    if phase == "probe":
        return 30, ["Read", "Skill", "ToolSearch", G1 + "search_threads", G2 + "list_drafts", "mcp__claude_ai_Google_Calendar__list_events",
                    "mcp__claude_ai_Apollo_io__apollo_users_api_profile", "mcp__firecrawl__firecrawl_scrape",
                    "mcp__firecrawl__firecrawl_credit_usage"]
    sys.exit(f"unknown phase {phase}")


def prompt_text(phase, session):
    now = datetime.datetime.now().astimezone()
    lines = [f"PHASE: {phase}", f"TODAY: {now:%A %Y-%m-%d %H:%M %Z}"]
    if session == 2:
        lines.append("RESUME: the previous session for this phase stopped on a plan rate limit. Re-read State.md and today's run note, skip steps already done (follow-ups drafted and queued, contacts found, drafts created), and continue from where it stopped.")
    if os.path.exists("data/draft_test"):
        lines.append("TEST MODE: follow the TEST MODE paragraph at the end of this prompt.")
    if os.environ.get("ALUMNI_COMPANIES"):
        lines.append("ALUMNI SEARCH: search only these companies, ignoring the usual selection: " + os.environ["ALUMNI_COMPANIES"])
    return "\n".join(lines) + "\n\n" + open("prompts/daily_run.md", encoding="utf-8").read()


def run_claude(binary, phase, budget, tools, session):
    cmd = [binary, "-p", "--chrome", "--permission-mode", "dontAsk", "--max-budget-usd", str(budget), "--allowedTools"] + tools
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NOWIN)
    p.stdin.write(prompt_text(phase, session).encode("utf-8"))
    p.stdin.close()
    out = []
    for raw in iter(p.stdout.readline, b""):
        line = raw.decode("utf-8", "replace")
        sys.stdout.write(line)
        sys.stdout.flush()
        out.append(line)
    return p.wait(), "".join(out)


def main():
    phase = sys.argv[1]
    os.environ["RECRUITER_UNATTENDED"] = "1"
    os.environ["RECRUITER_PHASE"] = phase
    budget, tools = tools_for(phase)
    binary = subprocess.run([PY, "scripts/pickclaude.py"], capture_output=True, text=True).stdout.strip()
    code = 1
    for session in (1, 2):
        code, out = run_claude(binary, phase, budget, tools, session)
        if "Exceeded USD budget" in out:
            subprocess.run([PY, "scripts/runguard.py", "budget-hit", phase, str(budget)], creationflags=NOWIN)
        if phase == "draft" and session == 1 and re.search(r"rate.?limit|usage limit|limit reached|429", out, re.I):
            subprocess.run([PY, "scripts/runguard.py", "alert", f"Plan rate limit hit in the draft run at {datetime.datetime.now():%H:%M}; resumed in a fresh session"],
                           creationflags=NOWIN)
            continue
        break
    os.makedirs("logs", exist_ok=True)
    with open("logs/sync_graph.log", "a", encoding="utf-8") as f:
        r = subprocess.run([PY, "scripts/sync_graph.py"], stdout=f, stderr=subprocess.STDOUT, creationflags=NOWIN)
        if r.returncode:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} sync_graph.py failed with exit {r.returncode}\n")
    sys.exit(code)


if __name__ == "__main__":
    main()
