import datetime
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
os.environ["PYTHONUTF8"] = "1"
os.environ["PYTHONIOENCODING"] = "utf-8"
sys.path.insert(0, os.path.join(ROOT, "scripts"))
PY = sys.executable.replace("pythonw.exe", "python.exe")
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
os.makedirs("logs", exist_ok=True)


def now():
    return datetime.datetime.now()


def log_to(name, text):
    with open(os.path.join("logs", name), "a", encoding="utf-8") as f:
        f.write(text + "\n")


def run_logged(args, name):
    with open(os.path.join("logs", name), "a", encoding="utf-8") as f:
        r = subprocess.run([PY] + args, stdout=f, stderr=subprocess.STDOUT, creationflags=NOWIN)
        if r.returncode:
            f.write(f"{now():%Y-%m-%d %H:%M:%S} {args[0]} failed with exit {r.returncode}\n")
    return r.returncode


def phase_run(phase, minutes, f):
    p = subprocess.Popen([PY, "scripts/phase.py", phase], stdout=f, stderr=subprocess.STDOUT, creationflags=NOWIN)
    w = subprocess.Popen([PY, "scripts/runguard.py", "watchdog", str(p.pid), str(minutes), phase], stdout=f, stderr=subprocess.STDOUT, creationflags=NOWIN)
    code = p.wait()
    w.terminate()
    return code


def main():
    trigger = sys.argv[1] if len(sys.argv) > 1 else "scheduler"
    import plat
    plat.keep_awake()
    run_logged(["scripts/runguard.py", "watch"], "guard.log")
    run_logged(["-c", "import sys; sys.path.insert(0, 'scripts'); import vault; vault.sync_missed()"], "guard.log")
    gate = subprocess.run([PY, "scripts/runguard.py", "start", trigger], capture_output=True, text=True, creationflags=NOWIN)
    if gate.returncode != 0:
        log_to("guard.log", f"{now():%Y-%m-%d %H:%M:%S} skip: {gate.stdout.strip()}")
        return
    log = os.path.join("logs", f"run-{now():%Y%m%d-%H%M%S}.log")
    auth = "interactive claude.ai sign-in (connectors need it)"
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"=== job-search-agent daily run {now()} | {gate.stdout.strip()} | auth: {auth} | screen locked: {'yes' if plat.screen_locked() else 'no'} ===\n")
        f.flush()
        closed = subprocess.Popen([PY, "scripts/closed.py", "20"], stdout=f, stderr=subprocess.STDOUT, creationflags=NOWIN)
        code = phase_run("draft", 180, f)
        closed.terminate()
        f.write(f"=== exit {code} at {now()} ===\n")
        f.flush()
        if os.path.exists("data/draft_timeout"):
            f.write("TIMEOUT: " + open("data/draft_timeout", encoding="utf-8").read() + "\n")
            os.remove("data/draft_timeout")
            phase_run("digest", 20, f)
            if os.path.exists("data/digest_timeout"):
                os.remove("data/digest_timeout")
    text = open(log, encoding="utf-8", errors="replace").read()
    codes = re.findall(r"^=== exit (\d+)", text, re.M)
    code = codes[-1] if codes else "1"
    res = subprocess.run([PY, "scripts/runguard.py", "finish", code, log], capture_output=True, text=True, creationflags=NOWIN)
    out = (res.stdout + res.stderr).strip()
    with open(log, "a", encoding="utf-8") as f:
        f.write(out + "\n")
        if "digest was not sent" in out:
            f.write(f"=== digest retry {now()} ===\n")
            f.flush()
            with open("data/run.lock", "w", encoding="utf-8") as lock:
                lock.write(now().strftime("%Y-%m-%dT%H:%M:%S"))
            phase_run("digest", 20, f)
            res = subprocess.run([PY, "scripts/runguard.py", "finish", code, log], capture_output=True, text=True, creationflags=NOWIN)
            out = (res.stdout + res.stderr).strip()
            f.write(out + "\n")
            if out.startswith("FAILED"):
                f.write("The job digest did not send after a retry.\n")
    run_logged(["scripts/queue_all.py"], "queue_all.log")
    run_logged(["scripts/action_label.py", "full"], "action_label.log")
    run_logged(["scripts/sync_graph.py"], "sync_graph.log")
    run_logged(["run.py", "vault-check"], "sync_graph.log")


if __name__ == "__main__":
    main()
