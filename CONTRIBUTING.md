# Contributing

Bug reports and fixes are welcome.

| Want to | Do this |
|---|---|
| Report a bug | Open an issue. Include your OS, Python version, the command you ran and the output of `run.py doctor`. Remove emails, names and keys first |
| Suggest a job source | Open an issue with the repo URL and the `sources` entry that works |
| Fix something | Fork, change, run `run.py test`, and open a pull request that says what you changed and how you checked it |

Before you open anything, run `git status` and check that you are not including `settings.json`, `profile.md`, a resume, a contact list, logs or the `data/` folder. They are in `.gitignore` for a reason.

Rules for changes:
- Nothing personal and nothing specific to one person, school, employer or company in code, prompts or docs. Preferences belong in `settings.json`.
- Code has no comments; explain in the pull request and the README.
- This project puts email in front of real people, so changes that make sending less careful will not be accepted.
