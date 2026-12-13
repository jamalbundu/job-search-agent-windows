import datetime
import json
import os
import signal
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATUS = os.path.join(ROOT, "data", "run_status.json")
STATE = os.path.join(ROOT, "data", "state.json")
LOCK = os.path.join(ROOT, "data", "run.lock")
FORCE = os.path.join(ROOT, "data", "force_test")
def _run_time():
    try:
        return datetime.time.fromisoformat(json.load(open(os.path.join(ROOT, "settings.json"), encoding="utf-8")).get("run_time", "06:00"))
    except (OSError, ValueError):
        return datetime.time(6, 0)


SCHEDULED = _run_time()
LATE_AFTER_MIN = 15
MAX_ATTEMPTS = 2
STALE_LOCK_HOURS = 4


def load(path, default):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def save(data):
    tmp = STATUS + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, STATUS)


def start(now, trigger):
    st = load(STATUS, {"days": {}})
    day = now.date().isoformat()
    rec = st["days"].get(day, {"attempts": []})
    force = os.path.exists(FORCE)
    if now.time() < SCHEDULED and not force:
        return 1, f"before {SCHEDULED:%H:%M}, not scheduled yet"
    if force:
        os.remove(FORCE)
        trigger += " (forced test)"
    if rec.get("success") and not force:
        return 1, "today's run already succeeded"
    if len(rec["attempts"]) >= MAX_ATTEMPTS and not force:
        return 1, f"{MAX_ATTEMPTS} attempts already failed today; next try tomorrow"
    if os.path.exists(LOCK):
        try:
            locked_at = datetime.datetime.fromisoformat(open(LOCK).read().strip())
        except ValueError:
            locked_at = datetime.datetime.fromtimestamp(os.path.getmtime(LOCK))
        age = (now - locked_at).total_seconds() / 3600
        if age < STALE_LOCK_HOURS:
            return 1, "another run is in progress"
    open(LOCK, "w").write(now.isoformat())
    late = (now - datetime.datetime.combine(now.date(), SCHEDULED)).total_seconds() > LATE_AFTER_MIN * 60
    rec["attempts"].append({"started": now.isoformat(timespec="minutes"), "trigger": trigger, "late": late})
    st["days"][day] = rec
    last_ok = max((d for d, r in st["days"].items() if r.get("success")), default=None)
    if last_ok:
        gap = (now.date() - datetime.date.fromisoformat(last_ok)).days - 1
        rec["missed_days"] = [(now.date() - datetime.timedelta(days=i)).isoformat() for i in range(gap, 0, -1)
                              if not st["days"].get((now.date() - datetime.timedelta(days=i)).isoformat(), {}).get("success")]
    save(st)
    return 0, f"starting{' LATE' if late else ''} at {now:%H:%M} via {trigger}"


def finish(now, code, log):
    st = load(STATUS, {"days": {}})
    day = now.date().isoformat()
    rec = st["days"].setdefault(day, {"attempts": [{"started": now.isoformat(timespec="minutes"), "trigger": "unknown", "late": False}]})
    att = rec["attempts"][-1]
    st_now = load(STATE, {})
    sent_at = st_now.get("last_digest_sent_at", "")
    sent = bool(sent_at) and sent_at[:16] >= att["started"]
    tracked = st_now.get("last_track") == day
    tail = ""
    try:
        lines = [l.strip() for l in open(log, encoding="utf-8", errors="replace") if l.strip() and not l.startswith("===")]
        tail = " / ".join(lines[-3:])[:300]
    except OSError:
        pass
    att.update({"finished": now.isoformat(timespec="minutes"), "exit": code, "digest_sent": sent, "log": os.path.basename(log)})
    early = "forced test" in att.get("trigger", "") and att["started"][11:16] < SCHEDULED.strftime("%H:%M")
    if code == 0 and sent and tracked and early:
        att["test"] = True
    elif code == 0 and sent and tracked:
        rec["success"] = True
    else:
        miss = "track did not run" if not tracked else "the digest was not sent"
        att["error"] = (f"claude exited with code {code}" if code else miss) + (f": {tail}" if tail else "")
    save(st)
    if os.path.exists(LOCK):
        os.remove(LOCK)
    return 0, "success" if rec.get("success") else "test run before the scheduled time done; the scheduled run still runs" if att.get("test") else f"FAILED: {att['error']}"


def add_alert(text, day=None, key="alerts"):
    st = load(STATUS, {"days": {}})
    d = (day or datetime.date.today()).isoformat()
    rec = st["days"].setdefault(d, {"attempts": []})
    if key == "alerts":
        if text not in rec.setdefault("alerts", []):
            rec["alerts"].append(text)
    else:
        rec[key] = text
    save(st)


def notes(today=None):
    st = load(STATUS, {"days": {}})
    today = today or datetime.date.today()
    rec = st["days"].get(today.isoformat(), {})
    out = list(rec.get("alerts", [])) + ([rec["short"]] if rec.get("short") else [])
    for d in rec.get("missed_days", []):
        out.append(f"No run on {d}: the computer was off or asleep all day, or every attempt failed.")
    prev = [(d, r) for d, r in sorted(st["days"].items()) if d < today.isoformat() and not r.get("success") and r.get("attempts")]
    for d, r in prev[-3:]:
        errs = [a.get("error", "did not finish") for a in r["attempts"]]
        out.append(f"The run on {d} failed ({len(errs)} attempt{'s' * (len(errs) > 1)}): {errs[-1]}")
    for a in rec.get("attempts", [])[:-1]:
        if a.get("error"):
            out.append(f"An earlier attempt today at {a['started'][11:16]} failed: {a['error']}")
    cur = (rec.get("attempts") or [{}])[-1]
    if cur.get("late") and "forced test" not in cur.get("trigger", "") and "manual" not in cur.get("trigger", ""):
        out.append(f"The scheduled run was missed (the computer was shut down or asleep) and ran late at {cur['started'][11:16]} via {cur.get('trigger')}.")
    elif cur.get("late"):
        out.append(f"Today's run was started by hand at {cur['started'][11:16]} ({cur.get('trigger')}).")
    return out


DRAFT_DEADLINE = (datetime.datetime.combine(datetime.date.today(), SCHEDULED) + datetime.timedelta(hours=2)).time()


def watch(now):
    st = load(STATUS, {"days": {}})
    s = load(STATE, {})
    alerts = s.get("missed_runs", [])
    have = {(a["date"], a["run"]) for a in alerts}
    new = []
    for back in (1, 0):
        day = now.date() - datetime.timedelta(days=back)
        past = back or now.time() >= DRAFT_DEADLINE
        if past and not st["days"].get(day.isoformat(), {}).get("success") and (day.isoformat(), "draft") not in have:
            new.append({"date": day.isoformat(), "run": "draft", "detail": f"the scheduled draft run on {day} had not finished by {DRAFT_DEADLINE:%H:%M}"})
    if new:
        s["missed_runs"] = (alerts + [dict(a, shown=False) for a in new])[-30:]
        save_state(s)
    return new


def save_state(s):
    tmp = STATE + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(s, fh, indent=2)
    os.replace(tmp, STATE)


def alert(day, run, detail):
    s = load(STATE, {})
    keep = [a for a in s.get("missed_runs", []) if (a["date"], a["run"]) != (day.isoformat(), run)]
    s["missed_runs"] = (keep + [{"date": day.isoformat(), "run": run, "detail": detail, "shown": False}])[-30:]
    save_state(s)


def alive(pid):
    import psutil
    return psutil.pid_exists(pid)


def kill_tree(pid, grace=10):
    import psutil
    try:
        root = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return
    procs = root.children(recursive=True) + [root]
    for p in procs:
        try:
            p.terminate()
        except psutil.NoSuchProcess:
            pass
    gone, left = psutil.wait_procs(procs, timeout=grace)
    for p in left:
        try:
            p.kill()
        except psutil.NoSuchProcess:
            pass


def last_step():
    data = os.path.join(ROOT, "data")
    files = [f for f in os.listdir(data) if f.endswith(".json") and not f.endswith(".lock")]
    if not files:
        return "none"
    f = max(files, key=lambda f: os.path.getmtime(os.path.join(data, f)))
    return f"{f} at {datetime.datetime.fromtimestamp(os.path.getmtime(os.path.join(data, f))):%H:%M}"


def undone(phase, day=None):
    s = load(STATE, {})
    d = (day or datetime.date.today()).isoformat()
    live = load(os.path.join(ROOT, "data", "drafts_live.json"), {}).get("date")
    weekend = datetime.date.fromisoformat(d).weekday() >= 5
    checks = {
        "draft": [("Gmail scan and track", s.get("last_track") == d), ("role discovery", s.get("last_discovery") == d),
                  ("alumni search", (s.get("alumni_search") or {}).get("date") == d),
                  ("today's drafts", weekend or (s.get("drafts_by_day") or {}).get(d, 0) > 0),
                  ("Drafts snapshot and vault sync", live == d), ("digest", str(s.get("last_digest_sent_at", ""))[:10] == d)],
        "digest": [("digest send", str(s.get("last_digest_sent_at", ""))[:10] == d)],
        "alumni": [("alumni search result", (s.get("alumni_search") or {}).get("date") == d)],
    }
    left = [name for name, done in checks.get(phase, []) if not done]
    return ", ".join(left) if left else "nothing detected as undone; check the log"


def budget_hit(phase, cap, now=None):
    now = now or datetime.datetime.now()
    detail = f"BUDGET HIT: {phase}, ${cap:g} cap at {now:%H:%M}, left undone: {undone(phase, now.date())}"
    alert(now.date(), f"budget-{phase}", detail)
    return detail


def watchdog(pid, minutes, run, poll=15):
    started = datetime.datetime.now()
    while alive(pid):
        if datetime.datetime.now() - started >= datetime.timedelta(minutes=minutes):
            step = last_step()
            kill_tree(pid)
            now = datetime.datetime.now()
            detail = (f"the {run} run that started at {started:%H:%M} was stopped at {now:%H:%M} after the {minutes:g}-minute limit; "
                      f"last data file written: {step}")
            alert(now.date(), run, detail)
            return detail
        time.sleep(poll)
    return None


if __name__ == "__main__":
    now = datetime.datetime.now()
    cmd = sys.argv[1]
    if cmd == "start":
        code, msg = start(now, sys.argv[2] if len(sys.argv) > 2 else "launchd")
    elif cmd == "watch":
        found = watch(now)
        code, msg = 0, "\n".join(f"MISSED RUN: {a['detail']}" for a in found) or "no missed runs"
    elif cmd == "watchdog":
        detail = watchdog(int(sys.argv[2]), float(sys.argv[3]), sys.argv[4])
        if detail:
            open(os.path.join(ROOT, "data", f"{sys.argv[4]}_timeout"), "w").write(detail)
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            import vault
            vault.append_issue(f"TIMEOUT: {detail}")
            vault.sync_missed()
        code, msg = 0, detail or "finished in time"
    elif cmd == "alert":
        add_alert(" ".join(sys.argv[2:]))
        code, msg = 0, "alert recorded"
    elif cmd == "budget-hit":
        msg = budget_hit(sys.argv[2], float(sys.argv[3]))
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import vault
        vault.append_issue(msg)
        vault.sync_missed()
        code = 0
    elif cmd == "finish":
        code, msg = finish(now, int(sys.argv[2]), sys.argv[3])
    else:
        code, msg = 0, "\n".join(notes())
    print(msg)
    sys.exit(code)
