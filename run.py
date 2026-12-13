import os as _o
import subprocess as _p
import sys as _s
if __name__ == "__main__" and _s.platform == "win32" and not _s.flags.utf8_mode:
    _o.environ["PYTHONUTF8"] = "1"
    _s.exit(_p.call([_s.executable, "-X", "utf8"] + _s.argv))
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts"))

import settings

if not settings.configured() and (sys.argv[1:2] or ["roles"])[0] not in ("doctor", "test"):
    sys.exit("Not set up yet: settings.json is missing. Run: python setup.py")

from common import load_env

load_env()

import digest
import jobs
import outreach
import pay
import track

from common import read_csv


def main():
    args = sys.argv[1:]
    cmd = args[0] if args else "roles"
    limit = int(args[args.index("--limit") + 1]) if "--limit" in args else 5
    if cmd == "roles":
        jobs.run()
    elif cmd == "contacts":
        outreach.contacts(limit)
    elif cmd == "draft":
        outreach.draft()
    elif cmd == "followups":
        outreach.followup_briefs()
        return
    elif cmd == "track":
        track.run()
    elif cmd == "all":
        jobs.run()
        track.run()
        outreach.contacts(limit)
        outreach.draft()
    elif cmd == "redraft":
        outreach.redraft()
    elif cmd == "resign":
        outreach.resign()
        return
    elif cmd == "ingest":
        outreach.ingest_draft_results()
    elif cmd == "digest":
        unqueued = digest.queue_first()
        import vault
        vault.sync_roles()
        try:
            import closed
            closed.run()
            vault.sync_roles()
        except Exception as e:
            print(f"Closed-role check failed, the digest goes on without it: {e!r}")
            vault.append_issue(f"Closed-role check failed: {e!r}")
        try:
            import board
            board.run()
        except Exception as e:
            from common import save_state, state
            print(f"Action items failed, the digest lists the last saved ones: {e!r}")
            save_state(dict(state(), action_problems=[f"the update failed and the list is the last saved one: {e!r}"]))
        try:
            import synccheck
            synccheck.run()
        except Exception as e:
            print(f"Sync check failed, the digest goes on without it: {e!r}")
            vault.append_issue(f"Sync check failed: {e!r}")
        digest.run(unqueued)
        return
    elif cmd == "draft-preview":
        outreach.preview()
        return
    elif cmd == "affiliation":
        import affinity
        affinity.run()
        return
    elif cmd == "discover":
        import discover
        discover.run()
    elif cmd == "vault":
        import vault
        vault.sync()
        return
    elif cmd == "preflight":
        import vault
        print("\n".join(vault.preflight(args[1:])))
        return
    elif cmd == "alumni-result":
        import vault
        reason = args[args.index("--reason") + 1] if "--reason" in args else ""
        pairs = [a for a in args[2:] if "=" in a and a != reason]
        counts = {k: int(v) for k, v in (p.rsplit("=", 1) for p in pairs)}
        print(vault.alumni_line(dict(alumni_search=vault.record_alumni(args[1], counts, reason))))
        return
    elif cmd == "note":
        import vault
        vault.append_issue(" ".join(args[1:]))
        return
    elif cmd == "screen":
        print("screen locked" if __import__("plat").screen_locked() else "screen unlocked")
        return
    elif cmd == "supersede":
        outreach.supersede(args[1:])
    elif cmd == "vault-links":
        import vault
        r = vault.link_all()
        print(f"Contacts linked: {r['contacts_linked']} | notes created: {len(r['notes_created'])}")
        print("\n".join(f"  created {n}" for n in r["notes_created"]))
        print("Contacts with no company: " + (", ".join(r["no_company"]) or "none"))
        import sync_graph
        sync_graph.print_links(r["links"])
    elif cmd == "vault-check":
        import vault
        import sync_graph
        links = sync_graph.link_report(vault.VAULT)
        sync_graph.print_links(links)
        sys.exit(1 if vault.check_bases() or links["offenders"] else 0)
    elif cmd == "firecrawl":
        import vault
        vault.record_firecrawl(int(args[1]) if len(args) > 1 else 0, " ".join(args[2:]))
        return
    elif cmd == "sync-check":
        import synccheck
        synccheck.run()
        return
    elif cmd == "action-items":
        import board
        print("\n".join(board.section(board.run(), board.today())))
        return
    elif cmd == "closed":
        import closed
        import vault
        closed.run()
        vault.sync_roles()
        return
    elif cmd == "pay":
        pay.run(read_csv("roles.csv"))
    elif cmd == "replies":
        track.replies()
    elif cmd == "calendar":
        track.calendar()
    elif cmd == "digest-sent":
        digest.mark_sent()
        return
    elif cmd == "approve":
        outreach.approve()
    elif cmd == "clear-halt":
        from common import save_state, state
        st = state()
        print("halt was: " + str(st.pop("halt", "") or "not set"))
        save_state(st)
        return
    elif cmd == "doctor":
        import doctor
        doctor.main()
        return
    elif cmd == "test":
        import check
        check.run()
        return
    else:
        sys.exit(f"Unknown command {cmd}. Use: roles | discover | pay | contacts [--limit N] | followups | draft | draft-preview | redraft | ingest | track | replies | calendar | affiliation | alumni-result | closed | digest | digest-sent | approve | resign | supersede <email>... | vault | vault-links | vault-check | sync-check | action-items | preflight | firecrawl [credits] [company] | note <text> | screen | doctor | clear-halt | all | test")
    digest.run()


if __name__ == "__main__":
    main()
