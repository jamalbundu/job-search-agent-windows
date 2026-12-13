# Job Search Agent for Windows

![Platform](https://img.shields.io/badge/platform-Windows-blue) ![Python](https://img.shields.io/badge/python-3.10%2B-blue) ![Runs with](https://img.shields.io/badge/runs%20with-Claude%20Code-orange) ![License](https://img.shields.io/badge/license-MIT-green)

A job-search system that runs on your own computer. It finds roles that match your filters, estimates pay, ranks them into tiers, tracks your applications from your inbox, and keeps everything as plain notes you can open in Obsidian. An optional outreach layer finds recruiters and alumni and writes short emails as Gmail **drafts**. Outreach is off until you turn it on, and nothing is sent until you queue it.

This is the Windows version. The Mac version is a separate repo: [job-search-agent-mac](https://github.com/jamalbundu/job-search-agent-mac).

> Nothing in this repo is tuned to a person. You supply your roles, cities, pay lines, companies, accounts and voice during setup, and they are saved in one file, `settings.json`, on your machine.

## Contents

| Section | What it covers |
|---|---|
| [What it does and does not do](#what-it-does-and-does-not-do) | Scope |
| [How it is built](#how-it-is-built) | Architecture in one table |
| [Requirements](#requirements) | Software and accounts |
| [Costs](#costs) | Paid services and rough monthly cost |
| [Quickstart](#quickstart) | Numbered, copy-paste steps |
| [Configuration reference](#configuration-reference) | Every key in `settings.json` |
| [Custom job sources](#custom-job-sources) | Adding your own lists and career pages |
| [Daily use](#daily-use) | Commands and what a day looks like |
| [Scheduler and send rules](#scheduler-and-send-rules) | When things run and what may send |
| [Turning outreach on](#turning-outreach-on) | The steps, in order |
| [Security](#security) | Where secrets live, what goes where |
| [Responsible use and disclaimer](#responsible-use-and-disclaimer) | Your obligations |
| [Limitations](#limitations) | What it cannot do |
| [Troubleshooting](#troubleshooting) | Common errors |
| [FAQ](#faq) | Short answers |
| [Updating](#updating) and [Uninstalling](#uninstalling) | Maintenance |
| [Windows and Mac differences](#windows-and-mac-differences) | What changes between the two repos |

## What it does and does not do

| It does | It does not |
|---|---|
| Pull entry-level roles from public GitHub job lists and, with Firecrawl, from company career pages | Apply to jobs for you |
| Filter by your title words, drop titles you exclude, keep US and remote-US roles | Cover roles outside the United States well (pay and city logic are US-only) |
| Estimate pay when a posting has none and sort roles into tiers T1 to T5 by your cities and pay lines | Guarantee any pay figure; estimates are estimates |
| Write one note per role, plus Applications, Contacts, Companies and a Dashboard, into a folder Obsidian can open | Need Obsidian to run; the notes are plain Markdown |
| Read your application inbox and track confirmations, assessments, interviews and rejections | Reply to anyone, delete mail, or change mail settings |
| Email you one daily digest | Send any other email by itself |
| Optionally find contacts with Apollo and write outreach emails as Gmail drafts | Use or scrape LinkedIn, attach your resume, or send a draft you did not queue |

## How it is built

| Part | Files | Role |
|---|---|---|
| Entry point | `run.py` | One command per job (`roles`, `vault`, `track`, `digest`, ...) |
| Setup | `setup.py` | Asks your questions, writes `settings.json`, creates your notes folder, checks keys |
| Config | `settings.json` (yours), `scripts/settings.py` (defaults and presets), `scripts/me.py` | The only place your preferences live |
| Role finder | `scripts/jobs.py`, `discover.py`, `pay.py`, `closed.py` | Lists, career pages, pay, closed-role checks |
| Notes | `scripts/vault.py`, `sync_graph.py`, `vault-template/` | Writes the notes folder |
| Tracker | `scripts/track.py`, `detect.py`, `board.py`, `action_label.py` | Applications, action items, Gmail labels |
| Digest | `scripts/digest.py`, `brief.py` | The daily email |
| Outreach | `scripts/outreach.py`, `affinity.py`, `queue_all.py`, `send_queue.py`, `send_due.py`, `mailer.py` | Contacts, briefs, draft checks, the send queue |
| Daily run | `scripts/daily.py`, `scripts/phase.py`, `scripts/runguard.py`, `prompts/daily_run.md` | Starts an unattended Claude Code session with a fixed tool list |
| Rules | `CLAUDE.md`, `style/message_style.md`, `Agent/Instructions.md` in your notes folder | What the agent may and may not do |
| Safety hook | `.claude/hooks/guard.py` | Blocks sends, deletes, LinkedIn and password pages regardless of any prompt |

Python does the bookkeeping. Claude Code does the parts that need reading and writing (inbox scan, career pages, emails) and hands results back to Python as JSON files in `data/`.

## Requirements

| Requirement | Needed for | Notes |
|---|---|---|
| Windows 10 or 11 | Everything | Runs natively in PowerShell. No WSL |
| Python 3.10 or newer, Git | Everything | `python --version`, `git --version` |
| Node.js LTS | Firecrawl and browser tools | https://nodejs.org |
| Claude Code and a Claude plan that includes it (or API billing) | Daily run, tracker, digest, outreach | https://claude.com/claude-code. The plain role finder needs neither |
| Obsidian | Viewing the notes as tables | Optional. https://obsidian.md, turn on the Bases core plugin |
| Gmail account 1 (the one you apply from) | Tracker, digest | 2-Step Verification on, plus an app password |
| Gmail account 2 (separate, outreach only) | Digest, outreach | Same. Keeps outreach away from your main inbox |
| Firecrawl account | Career-page discovery, outreach research | https://firecrawl.dev |
| Apollo account | Outreach contacts | https://apollo.io, connected in claude.ai |
| Google Chrome with the Claude in Chrome extension | Outreach alumni search | Optional |
| A computer that is on and signed in at run time | Daily run | A missed run is caught up at the next login or 30-minute check |

Pick only the parts you want:

| You want | You need |
|---|---|
| Role finder and notes | Python, Git |
| Plus career pages | Claude Code, Node.js, Firecrawl |
| Plus application tracker | Claude Code, Gmail account 1 connected in claude.ai |
| Plus daily digest | Gmail account 2 as well |
| Plus outreach | Apollo, a finished `profile.md` and `resume.pdf` |

## Costs

Rough figures only. Check each service's current pricing page before you sign up; plans change.

| Service | Free tier | Typical paid use here |
|---|---|---|
| GitHub job lists, Gmail, Obsidian, this code | Free | Free |
| Claude (Claude Code) | No unattended use on the free plan | A paid Claude plan, or API billing. An outreach day uses far more than a role-finder day |
| Firecrawl | A small one-time credit grant | A starter plan is enough for career pages; set `firecrawl_monthly_credits` to your plan |
| Apollo | A small monthly credit grant | A basic plan if you send more than a few emails a week; set `apollo_daily_credits` to what you can spend |

The role finder by itself costs nothing. `scripts/phase.py` passes a spending cap to every Claude Code session (`draft_budget_usd` in `settings.json`, default 500, for the draft phase and 30 for the others). It only matters on API billing, so lower it there.

## Quickstart

About 15 minutes for the role finder, about 45 with everything.

1. Install the tools.
   ```
   winget install Python.Python.3.12
   winget install Git.Git
   ```
   Close PowerShell and open a new one. Optional for now: `winget install OpenJS.NodeJS.LTS`, Claude Code (https://claude.com/claude-code), Obsidian (https://obsidian.md). Do not put the folder inside OneDrive.
2. Get the code.
```
cd $HOME
git clone https://github.com/jamalbundu/job-search-agent-windows.git
cd job-search-agent-windows
```
3. Run setup and answer the questions. Press Enter to accept a default or to skip an optional one.
```
python setup.py
```
4. Find roles and write the notes.
```
python run.py roles
python run.py vault
```
5. Open the notes folder (default `C:\Users\<you>\JobSearch`) in Obsidian with "Open folder as vault", turn on Settings, Core plugins, **Bases**, and open `Roles`. Without Obsidian, read `roles.csv` or the Markdown files in the `Roles` folder.
6. See what is still missing for the features you want.
```
python run.py doctor
```

That is the whole role finder. Stop here if that is all you want. For the rest:

7. In claude.ai, Settings, Connectors, connect **Gmail** (the account you apply from, first), then **Gmail** again (your outreach account), **Google Calendar** and **Apollo**. Run `claude` once in a terminal and sign in.
8. Create an app password for each Gmail account at https://myaccount.google.com/apppasswords (2-Step Verification must be on), then run setup again so it can test and store them and find the second connector.
```
python setup.py
```
9. Start the daily run when you are ready. It is not scheduled until you do this.
```
python setup.py --schedule
```

What setup asks for:

| Group | Questions |
|---|---|
| Roles | Field (three presets or your own), title words, level wording |
| Places and pay | Cities (Remote counts), the yearly pay you call high and the pay you call acceptable |
| Companies | Ones you want most, ones to never show or contact, past employers (never cold-emailed) |
| Accounts | Gmail you apply from, second Gmail for outreach, time zone |
| About you | Name, optional school, degree, graduation, a one-line intro, signature details, organizations |
| Limits and times | Apollo and Firecrawl credits, drafts per day and per company, send window, daily run time |
| Files | Notes folder, resume path, experience, projects, things to never mention, a writing sample, extra job lists |
| Keys | Firecrawl API key (checked against Firecrawl), Gmail app passwords (checked by signing in). Typed hidden, never written to this folder |

## Configuration reference

Everything is in `settings.json`, written by setup, read on every run, never committed. Edit it in any text editor. To answer the questions again, run `python setup.py --reconfigure` (the old file is kept as `settings.backup.json`). To store or replace the Gmail app passwords, run `python setup.py --passwords`. `profile.md`, `resume.pdf`, `target_companies.txt` and `suppression.csv` sit beside it.

| Key | Default | Meaning |
|---|---|---|
| `first_name`, `last_name`, `pronouns` | from setup | Used in the signature and the agent's notes |
| `apps_email` | blank | Gmail you apply from. Blank turns off tracker, digest and outreach |
| `outreach_email` | blank | Separate Gmail for outreach and the digest |
| `outreach_connector` | blank | Id of the second Gmail connector in Claude Code, set by `setup.py --connector <id>` |
| `phone`, `linkedin`, `title_line`, `degree_line`, `brand_color` | blank | Signature lines; blank ones are left out |
| `school`, `school_short`, `school_domain`, `grad_year` | blank | Optional. Enables the alumni search and the school check in emails |
| `intro_line` | built from your answers | The one line that says who you are in an email |
| `timezone` | `America/New_York` | IANA name; used for send times |
| `vault_path` | `~/JobSearch` | Your notes folder. It must be a folder used only by this tool: the scripts rewrite links and properties in every note inside it. Never point it at an existing Obsidian vault |
| `role_family`, `role_title`, `level_label` | from setup | Wording for the field, a typical title and the level |
| `titles_include` | from setup | Regex a job title must match |
| `titles_exclude` | senior, staff, lead, intern, II, III and similar | Regex that drops a title. This is how you set seniority |
| `lead_title`, `team_titles`, `focus_areas`, `contact_skip_titles` | from the preset | Which job titles count as a teammate, a manager, or someone to skip when picking contacts |
| `sources` | SimplifyJobs New-Grad-Positions; the software engineering preset adds two public new-grad lists named for one hiring season | Job lists, see [Custom job sources](#custom-job-sources). Replace season-named lists when they go stale |
| `simplify_section` | from the preset | Section name used if a SimplifyJobs-style repo has no data file |
| `top_cities` | `["Remote"]` | Cities that count for tiers 1 and 2. Built-in metro names (New York, San Francisco Bay Area, Seattle, Boston, Chicago, Austin, and more in `scripts/discover.py`) or any `City` or `City, ST` |
| `pay_tier_high`, `pay_tier_mid` | 120000, 90000 | The two pay lines between tiers |
| `pay_floor`, `pay_ceiling` | 60000, 400000 | Estimates outside this range are clamped and listed for review |
| `lca_titles` | from the preset | Titles used when reading Department of Labor wage filings, if you add that data |
| `target_companies.txt` | empty | One company per line; searched for contacts first |
| `suppression.csv` | blocked companies from setup | Never shown or contacted. A row with a blank email blocks a whole company |
| `past_employers` | from setup | Never cold-emailed |
| `affiliations`, `affiliation_check` | empty, false | Organizations you belong to. When on, the agent looks for public proof that a contact shares one and may mention it in one sentence |
| `company_aliases` | `{}` | Optional name map, for example `{"acme inc": "Acme"}`, so two spellings count as one company |
| `apollo_daily_credits`, `firecrawl_monthly_credits` | 0, 0 | Your spending limits; the agent stops at them |
| `outreach_enabled` | `false` | Master switch for contact search and drafting |
| `daily_email_ceiling`, `company_day_cap` | 10, 2 | Most new first-email drafts per day and per company per day |
| `auto_queue` | `false` | `false`: drafts wait until you queue them. `true`: the day's drafts are queued for the next send window |
| `split_first_emails` | `false` | `true` drafts about half of first emails in the account you apply from |
| `send_start`, `send_end` | 08:00, 13:00 | Window in which queued first emails may send (follow-ups until 20:00) |
| `run_time` | 06:00 | Earliest time the daily run may start |
| `draft_budget_usd` | 500 | Spending cap passed to Claude Code for the draft phase (API billing only) |
| `season_start` | about four months before setup | Applications before this date are not counted |
| `opener_labels` | none | Optional map of label to phrase, used to group your sent emails by opening line in the weekly "what's working" notes |
| `data/no_send_days.json` | none | Optional file `{"dates": ["2030-01-01"]}` of days when nothing sends |
| `data/closed_approved` | none | Create this empty file to let the closed-role check archive roles instead of only previewing |

Other things you can change: `style/message_style.md` (default voice) and `style/my_style.md` (your own rules, never committed), `profile.md` (the only facts an email may state), and `Agent/Instructions.md` in your notes folder (the full rule book).

## Custom job sources

`sources` in `settings.json` is a list. Each entry needs `name`, `url` and `kind`.

| `kind` | Use for | Extra field |
|---|---|---|
| `simplify` | A repo laid out like SimplifyJobs/New-Grad-Positions | none |
| `markdown` | Any public Git repo whose Markdown file has a table with a Company column and a link column | `file`, for example `README.md` |

Example:
```
"sources": [
  {"name": "simplify", "url": "https://github.com/SimplifyJobs/New-Grad-Positions.git", "kind": "simplify"},
  {"name": "my-list", "url": "https://github.com/example-user/example-job-list.git", "kind": "markdown", "file": "README.md"}
]
```

The default lists are public repos kept by other people; they change every season, so update `sources` when a list goes stale. Company career pages are a second source: add companies to `target_companies.txt`, and with Firecrawl connected the daily run finds and reads each company's careers page (`data/career_pages.json` holds the URLs and can be edited). `python run.py doctor` tells you if a source entry is incomplete.

## Daily use

Run from the repo folder.

| Command | What it does |
|---|---|
| `python run.py roles` | Pulls the lists, filters, prices new roles, rewrites `roles.csv` |
| `python run.py vault` | Writes roles, applications and contacts into the notes folder |
| `python run.py pay` | Refreshes pay for roles without it |
| `python run.py doctor` | Lists what is missing and how to fix it |
| `python run.py test` | Built-in self check |
| `python run.py vault-check` | Checks the notes folder for broken tables and links |
| `python run.py clear-halt` | Clears the pause set after a high bounce rate or a blocked-message notice. Fix the cause first |
| `python run.py approve` | Ends the 5-draft outreach trial |
| `python scripts/queue_all.py --dry-run` | Shows which drafts would be queued and when |
| `python scripts/queue_all.py --confirm` | Queues the reviewed drafts for the send window |
| `python scripts\daily.py manual` | Runs the whole daily run once, now |

`track`, `discover`, `contacts`, `draft`, `followups`, `digest` and the rest are steps of the daily run that Claude Code performs; `CLAUDE.md` lists them all.

Role tiers (separate buckets; pay is the midpoint of the posted or estimated range):

| Tier | Location | Pay |
|---|---|---|
| T1 | One of your `top_cities` | `pay_tier_high` or more |
| T2 | One of your `top_cities` | `pay_tier_mid` or more |
| T3 | Anywhere else | `pay_tier_high` or more |
| T4 | Anywhere else | `pay_tier_mid` or more |
| T5 | Everything else, including unknown pay | |

Views in `Roles`: All roles, T1 to T5, Have a contact, Last 24h, Not applied. To give a company priority for outreach, star its application-confirmation email in Gmail.

## Scheduler and send rules

Nothing is scheduled until you run `python setup.py --schedule`. That installs three jobs:

| Job | When | What |
|---|---|---|
| `JobSearchAgentDaily` (Task Scheduler) | At login and every 30 minutes, but a guard lets it start only after `run_time`, once a day, with at most two attempts | The daily run: inbox scan, roles, notes, drafts if outreach is on, digest |
| `JobSearchAgentSend` | Every 5 minutes | Sends only rows in `data/send_queue.csv`, which only you (or `auto_queue`) create |
| `JobSearchAgentLabel` | Every 30 minutes | Keeps two Gmail labels current: "Recruiting - Action" and "Recruiting - Replied". No Claude involved |

Remove them with `python setup.py --unschedule`.

| Rule | Detail |
|---|---|
| Outreach is off by default | `outreach_enabled` is `false`; contact search and drafting refuse to run |
| Trial | After you turn it on, at most 5 drafts in total until `python run.py approve` |
| Drafts only | The agent creates Gmail drafts. A hook blocks every send except the one daily digest to your own address |
| Queueing is yours | With `auto_queue` false nothing is queued until `python scripts/queue_all.py --confirm` |
| Send window | `send_start` to `send_end` on weekdays, 45 to 75 seconds apart; follow-ups until 20:00 |
| No weekends or listed days | Nothing sends on Saturday, Sunday or dates in `data/no_send_days.json` |
| Cancel by deleting | Delete a draft before its send time and it is skipped for good |
| Last-second checks | Before each send: draft still exists, person not suppressed, has not written to you, not already emailed |
| One follow-up | One reply in the same thread after 7 days, never after a reply or bounce |
| Pauses | A bounce rate above 3% over the last 100 sends stops new first emails; a blocked-message notice stops all sends |
| Limits | `daily_email_ceiling`, `company_day_cap`, `apollo_daily_credits`, `firecrawl_monthly_credits` |
| Timeouts | A draft run is stopped after 180 minutes, a digest run after 20 |

## Turning outreach on

1. Finish `profile.md` (no FILL IN left) and put `resume.pdf` in the folder. Emails may only state what is written there.
2. Read `CLAUDE.md` and `Agent/Instructions.md` in your notes folder.
3. Set `apollo_daily_credits` and `firecrawl_monthly_credits` to what you are willing to spend, and keep `daily_email_ceiling` low.
4. Set `"outreach_enabled": true` in `settings.json`.
5. Let it draft for a few days. Read every draft in Gmail. Delete what you do not like.
6. Queue the ones you want: `python scripts/queue_all.py --confirm`.
7. When you trust it, `python run.py approve` lifts the 5-draft trial.

To turn it off again, set `outreach_enabled` back to `false`.

## Security

| Item | Where it lives | Notes |
|---|---|---|
| Gmail app passwords | Windows Credential Manager, service `recruiter-send` | Typed hidden during setup, tested by signing in to Gmail, never written to a file in this folder |
| Firecrawl API key | Claude Code's own user settings (`claude mcp add`) | Typed hidden, checked against Firecrawl's credit endpoint. It is passed once on a command line to `claude mcp add` |
| Apollo, Gmail and Calendar access | Connectors in your claude.ai account | No keys here |
| Your settings, profile, resume, contacts, applications, logs | This folder, all listed in `.gitignore` | `git status` stays clean after setup. Check it before any commit |
| Your notes | `vault_path`, outside this folder by default | Never in the repo |

What is sent where:

| To | What |
|---|---|
| github.com | Clones of the public job lists and of the Obsidian note skills |
| Job sites and their public job-board APIs (Greenhouse, Lever, Ashby, Workday) | Plain page requests to read pay and whether a role is still open |
| Gmail (IMAP and SMTP) | Sign-in with your app password, labels, and the emails you queued |
| Anthropic (Claude Code) | The text the agent reads and writes: emails from your inbox, pages, your profile, drafts |
| Firecrawl, Apollo | The pages and people the agent looks up, through your own accounts |

Two things to know. The preflight check copies the cookie file of the Chrome DevTools browser profile to a temporary folder and reads only the names and expiry dates of Apollo's cookies to tell whether Apollo is signed in; it never reads cookie values. And unattended runs use Claude Code's `--permission-mode dontAsk` with a fixed list of allowed tools (in `scripts/phase.py`) plus the guard hook.

Never commit a key, password, resume or contact list. If you ever do, change the key at the service first, then remove it from history. Report a security problem as described in [SECURITY.md](SECURITY.md).

## Responsible use and disclaimer

- You are responsible for how you use this. It can put email in front of real people under your name.
- Keep outreach low in volume and personal. Read every draft. This is for a job seeker writing short notes to a few people a day, not for bulk or sales email.
- Follow the law where you and your recipients are, including anti-spam law (CAN-SPAM in the US, CASL in Canada, GDPR and PECR in the UK and EU): real name, honest subject, and stop when someone asks. Put anyone who opts out in `suppression.csv`.
- Follow the terms of service of every service and site it touches: Gmail, Apollo, Firecrawl, Anthropic, GitHub, the job lists and the career sites it reads. Sending too much mail can get a Gmail account limited or suspended.
- Contact details are personal data. Keep them on your machine and delete anyone's details if they ask.
- No guarantees. Pay figures are estimates, role lists can be wrong or stale, and the agent can make mistakes. Provided as is, without warranty; see [LICENSE](LICENSE).
- Not affiliated with or endorsed by Anthropic, Google, Apollo, Firecrawl, Obsidian, GitHub, SimplifyJobs or any other list maintainer or company named here. Names belong to their owners.

## Limitations

| Limitation | Detail |
|---|---|
| United States only | Location matching, pay estimates and the Apollo contact filter assume the US |
| English and Gmail only | No Outlook or other mail |
| Entry-level by default | The default `titles_exclude` drops senior titles and internships; edit it for another level. Public lists exist mostly for new-grad roles |
| No work-authorization or sponsorship filter | The lists do not carry it reliably; check each posting |
| Remote is a city | Add or remove `Remote` in `top_cities`; there is no separate hybrid setting |
| Outreach is tuned for hiring teams | Presets exist for software engineering, product management and data. For other fields, check `team_titles` and `contact_skip_titles` |
| Windows version is less tested | See [Windows and Mac differences](#windows-and-mac-differences) |
| Needs your computer | No cloud component; a laptop that is off does nothing |

## Troubleshooting

| Problem | Fix |
|---|---|
| `Not set up yet: settings.json is missing` | Run `python setup.py` |
| `python` not found | Install Python (`winget install Python.Python.3.12`), open a new PowerShell window. If `python` opens the Microsoft Store, turn off the python aliases in Settings, Apps, Advanced app settings, App execution aliases |
| Setup says MISSING: git | Install Git, open a new terminal, run setup again |
| Gmail did not accept the app password | Use the 16-character app password, not your normal one; 2-Step Verification must be on; the address must match |
| Firecrawl rejected that key | Copy the key again from the Firecrawl dashboard; run setup again |
| Second Gmail connector id is not set | `claude mcp list`, find `claude.ai Gmail_1a2b3c4d`, then `python setup.py --connector 1a2b3c4d` |
| A source parsed to ZERO rows | That list changed format or moved; fix or remove it in `sources` |
| No roles after `roles` | Check `titles_include` (a regex) and `top_cities`; `python run.py doctor` validates both |
| Roles table is empty in Obsidian | Turn on the Bases core plugin; run `python run.py vault` |
| The daily run did not start | `logs/guard.log` says why (already ran, before `run_time`, two failed attempts). Newest `logs/run-*.log` has the run itself |
| Outreach is off ... Nothing was searched or drafted | Expected until `outreach_enabled` is `true` |
| OUTREACH HALTED in the digest | Read the reason, fix it, then `python run.py clear-halt` |
| Anything else | Open a terminal here, run `claude`, paste the error. It can read the logs |

## FAQ

| Question | Answer |
|---|---|
| Do I need Obsidian? | No. It only makes the notes folder pleasant to browse |
| Can I use my existing Obsidian vault? | No. Give this tool its own folder. It edits every note in its folder, and setup refuses a folder that already holds other files |
| Do I need two Gmail accounts? | Only for the digest and outreach. One is enough for the tracker, none for the role finder |
| Can it email people without me? | Not by default. Only if you set both `outreach_enabled` and `auto_queue` to `true`, and then only inside your send window and limits |
| Where is my data? | In this folder and your notes folder. Nothing is uploaded except what the table in Security lists |
| Can I change the email voice? | Yes: `style/my_style.md` for your own rules and the "My voice" sample in `profile.md` |
| Can I use it for senior roles? | Edit `titles_exclude` and `level_label` and add sources for that level; the default public lists are new-grad lists |
| What does it add to my Gmail? | Three labels: `recruiter-agent` on drafts and sent mail the agent created, `Recruiting - Action` on threads that need you, and `Recruiting - Replied` (with a sublabel per company) on threads where someone answered. It never deletes mail; the send job removes only the one draft it has just sent |
| Will setup change files in the repo? | No. It only creates ignored files, so `git status` stays clean and updates are a plain `git pull` |
| How do I start over? | See [Uninstalling](#uninstalling), then run setup again |

## Updating

```
python setup.py --update
```
This runs `git pull` and reinstalls the Python packages. Your `settings.json`, profile, lists, data and notes are not touched. If `vault-template/Agent/Instructions.md` changed, copy the parts you want into the copy in your notes folder.

## Uninstalling

1. `python setup.py --unschedule`
2. Remove the stored Gmail app passwords: open Credential Manager, Windows Credentials, and remove the `recruiter-send` entries.
3. Remove the tools from Claude Code if you do not use them elsewhere: `claude mcp remove firecrawl` and `claude mcp remove chrome-devtools`.
4. Delete this folder and your notes folder.
5. Optionally disconnect Gmail, Calendar and Apollo in claude.ai, and delete the app passwords in your Google account.

## Windows and Mac differences

| | Mac | Windows |
|---|---|---|
| Repo | [job-search-agent-mac](https://github.com/jamalbundu/job-search-agent-mac) | [job-search-agent-windows](https://github.com/jamalbundu/job-search-agent-windows) |
| Command | `python3` | `python` |
| Scheduler | launchd agents | Task Scheduler tasks |
| Password store | Keychain | Credential Manager (through the `keyring` package) |
| Daily run scripts | `scripts/daily.sh`, `scripts/phase.sh` (zsh) | `scripts/daily.py`, `scripts/phase.py` |
| Extra Python packages | none | `keyring`, `psutil`, `tzdata` |
| Testing | Derived from a setup that ran daily on a Mac; the public version was then reworked and re-tested with dummy data, not with live accounts | Ported without a Windows machine. Setup, the self check and the role finder were exercised on Linux with Windows stand-ins. Scheduling, the credential store and screen-lock checks have never run on real Windows. Expect to report a bug |

## License

MIT, see [LICENSE](LICENSE). See [CONTRIBUTING.md](CONTRIBUTING.md) to help.
