import datetime
import glob
import os
import re

import me
from common import load_json, norm, read_csv, save_state, state, today

SORTS = {"Roles.base": (("All roles", "T1", "T2", "T3", "T4", "T5", "Have a contact", "Last 24h", "Not applied"), ("formula.Day", "formula.PayMid", "first_seen")),
         "Applications.base": (("Pipeline", "Active only"), ("formula.Rank", "starred", "date_applied"))}


def address(e):
    local, _, dom = (e or "").strip().lower().partition("@")
    return local.replace(".", "").split("+")[0] + "@" + dom


def fix_sorts(text, views, keys):
    fixed = []
    want = "    sort:\n" + "".join(f"      - property: {k}\n        direction: DESC\n" for k in keys)
    parts = re.split(r"(?m)^(?=  - type: )", text)
    for i, p in enumerate(parts):
        m = re.search(r"(?m)^    name: (.+)$", p)
        if m and m.group(1).strip() in views:
            s = re.search(r"(?m)^    sort:\n(?:      .*\n?)+", p)
            tier_first = want.replace("    sort:\n", "    sort:\n      - property: formula.Tier\n        direction: ASC\n", 1)
            if s and s.group(0).rstrip("\n") not in (want.rstrip("\n"), tier_first.rstrip("\n")):
                parts[i] = p[:s.start()] + want + p[s.end():]
                fixed.append(m.group(1).strip())
    return "".join(parts), fixed


def check_sorts(vault_dir):
    fixed = []
    for name, (views, keys) in SORTS.items():
        f = os.path.join(vault_dir, name)
        text = open(f, encoding="utf-8").read()
        new, done = fix_sorts(text, views, keys)
        if done:
            tmp = f + ".tmp"
            open(tmp, "w", encoding="utf-8").write(new)
            os.replace(tmp, f)
            fixed.append(f"{name}: the sort of {', '.join(done)} had changed (a column header click does this) and was put back")
    return fixed


def check_roles(roles, notes, props, role_id):
    out, by = [], {}
    for f in notes:
        m = re.search(r" - ([0-9a-f]{8})\.md$", f)
        if m:
            by.setdefault(m.group(1), []).append(f)
    live = [r for r in roles if r["status"] in ("new", "open") and r.get("url")]
    missing = [r for r in live if role_id(r["url"]) not in by]
    out += [f"role without a note: {r['company']}: {r['title']}" for r in missing]
    out += [f"role with {len(v)} notes: {os.path.basename(v[0])}" for v in by.values() if len(v) > 1]
    ids = {role_id(r["url"]) for r in roles if r.get("url")}
    out += [f"role note with no role in roles.csv: {os.path.basename(f)}" for k, v in by.items() if k not in ids for f in v if os.path.basename(os.path.dirname(f)) == "Roles"]
    for r in live:
        blank = [k for k in ("first_seen", "posted_date", "pay_low", "pay_high", "pay_basis") if not r.get(k)]
        if blank:
            out.append(f"role with no {', '.join(blank)}: {r['company']}: {r['title']}")
        elif int(r["pay_high"]) > 1000000 or int(r["pay_low"]) < 10000:
            out.append(f"role with impossible pay {r['pay_low']}-{r['pay_high']}: {r['company']}: {r['title']}")
    for r in live:
        f = (by.get(role_id(r["url"])) or [""])[0]
        if f and os.path.basename(os.path.dirname(f)) != "Roles":
            out.append(f"open role filed under {os.path.basename(os.path.dirname(f))}: {r['company']}: {r['title']}")
        elif f and props(f).get("status") not in ("new", "seen"):
            out.append(f"open role whose note says {props(f).get('status')}: {r['company']}: {r['title']}")
    return out


def check_applied(roles, apps, match):
    return [f"applied role still on the Roles tab: {r['company']}: {r['title']}" for r in roles
            if r["status"] in ("new", "open") and r.get("url") and match(r, apps)[0] in ("link", "title", "fuzzy")]


def check_applications(apps, notes, seen, stars, day, ids_of, stage):
    out, dup = [], {}
    by = {(norm(n["company"]), norm(n["role"])): n for n in notes}
    for a in apps:
        if a.get("confirmed") == "no" or not a.get("company"):
            continue
        for i in ids_of(a):
            dup.setdefault(i, []).append(a)
        n = by.get((norm(a["company"]), norm(a["role"]))) or (next((x for x in notes if norm(x["company"]) == norm(a["company"]) and x["role"].startswith("(role not named")), None) if not a["role"] else None)
        label = f"{a['company']}: {a['role'] or '(role not named)'}"
        if not n:
            out.append(f"application without a note: {label}")
        else:
            if bool(n["starred"]) != (a.get("starred") == "yes"):
                out.append(f"star differs between the log and the note: {label}")
            if n["status"] != stage(a["status"]):
                out.append(f"status differs: {label} is {a['status']} in the log and {n['status']} in the note")
    out += [f"one email logged as {len(v)} applications: {', '.join(x['company'] + ': ' + x['role'] for x in v)}" for v in dup.values() if len(v) > 1]
    known = set(dup)
    for i, c in seen.items():
        if c.get("kind") == "applied" and i not in known and not c.get("ignored"):
            out.append(f"confirmation email with no application{' (waiting for your yes)' if c.get('review') else ''}: {c['company']}: {c['role'] or '(role not named)'} {c['date']}")
    if stars.get("date") != day.isoformat():
        out.append("stars were not read from Gmail today, so none were changed")
    for x in stars.get("starred", []):
        if x.get("message_id") not in known and x.get("application", True) and not seen.get(x.get("message_id"), {}).get("ignored"):
            if not seen.get(x.get("message_id"), {}).get("review"):
                out.append(f"starred email with no application: {x.get('subject') or x.get('company')}")
    return out


def check_queue(queue, drafts, sent, day):
    out = []
    fresh = drafts.get("date") == day.isoformat()
    ids, to = {d["id"] for d in drafts.get("drafts", [])}, {address(d.get("to")) for d in drafts.get("drafts", [])}
    if not fresh:
        out.append("the Drafts folder was not read today, so queued rows were not compared with it")
    mail = {address(x["to"]) for x in sent.get("sent", [])}
    for q in queue:
        who = f"{q['to']} ({q['company']}, {q['kind']})"
        mine = q["account"] == me.OUTREACH
        if q["status"] == "pending" and fresh and mine and q["draft_id"] not in ids and address(q["to"]) not in to:
            out.append(f"queued email has no draft any more: {who}")
        if q["status"] == "pending" and q["kind"] == "first" and address(q["to"]) in mail:
            out.append(f"queued email was already sent by hand: {who}")
        if q["status"] == "sent" and fresh and mine and q["draft_id"] in ids:
            out.append(f"sent email still has its draft: {who}")
        if q["status"] == "sending":
            out.append(f"email stuck in sending: {who}")
        if q["status"] == "sent" and (day - datetime.date.fromisoformat(q["sent_at"][:10])).days <= 3 and q["sent_at"][:10] < day.isoformat():
            if sent.get("date") == day.isoformat() and address(q["to"]) not in mail:
                out.append(f"marked sent but not found in Sent: {who}")
    recent = [q for q in queue if q["status"] == "sent" and (day - datetime.date.fromisoformat(q["sent_at"][:10])).days <= 3]
    if recent and sent.get("date") != day.isoformat():
        out.append("the Sent folder was not listed today, so recent sends were not compared with it")
    live = [address(q["to"]) + q["kind"] for q in queue if q["status"] in ("pending", "sending", "sent")]
    out += [f"recipient queued or sent more than once: {k}" for k in sorted({x for x in live if live.count(x) > 1})]
    return out


def run(day=None):
    import sync_graph
    import vault
    from track import CONFIRMATIONS, email_ids
    day, fixed = day or today(), []
    vault.refresh_graph()
    c = vault.sync_roles()
    if c["created"] or c["moved"] or c["duplicates removed"]:
        fixed.append(f"role notes: {c['created']} created, {c['moved']} moved, {c['duplicates removed']} duplicates removed")
    fixed += check_sorts(vault.VAULT)
    roles, apps = read_csv("roles.csv"), read_csv("applications.csv")
    seen, stars = load_json(CONFIRMATIONS, {}), load_json("data/stars_seen.json", {})
    notes = []
    for f in glob.glob(os.path.join(vault.VAULT, "Applications", "*.md")):
        p = vault.props(f)
        if p.get("status") != "removed":
            notes.append({"company": vault.unlink(p.get("company")), "role": str(p.get("role") or ""), "status": str(p.get("status") or ""), "starred": p.get("starred") is True})
    drift = check_roles(roles, glob.glob(os.path.join(vault.VAULT, "Roles", "**", "*.md"), recursive=True), vault.props, vault.role_id)
    drift += check_applied(roles, vault.applied_sources(), vault.app_match)
    drift += check_applications(apps, notes, seen, stars, day, email_ids, sync_graph.norm_stage)
    drift += check_queue(read_csv("data/send_queue.csv"), load_json("data/drafts_live.json", {}), load_json("data/sent_seen.json", {}), day)
    drift += [f"vault links: {o}" for o in sync_graph.link_report(vault.VAULT)["offenders"]]
    lines = [f"fixed, {x}" for x in fixed] + drift
    s = state()
    s["sync_drift"] = lines if len(lines) <= 12 else lines[:12] + [f"{len(lines) - 12} more in the run note"]
    save_state(s)
    if lines:
        vault.set_section(vault.run_note(), "Sync check", [f"- {x}" for x in lines])
    else:
        vault.remove_section(vault.run_note(), "Sync check")
    print(f"Sync check: {len(fixed)} fixed, {len(drift)} differences" + "".join(f"\n  - {x}" for x in lines))
    return lines
