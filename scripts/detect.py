import re

import me
from common import norm

ATS = ("oracle.com", "oraclecloud.com", "myworkday.com", "myworkdayjobs.com", "workday.com", "greenhouse.io", "greenhouse-mail.io", "lever.co", "icims.com",
       "smartrecruiters.com", "ashbyhq.com", "taleo.net", "successfactors.com", "successfactors.eu", "avature.net", "jobvite.com", "workable.com",
       "gem.com", "tal.net", "yello.co", "eightfold.ai", "bamboohr.com", "rippling.com", "ycombinator.com", "applytojob.com", "ultipro.com", "dayforce.com",
       "paylocity.com", "breezy.hr", "recruitee.com", "teamtailor.com", "hirevue.com", "hackerrank.com", "hackerrankforwork.com", "codesignal.com")
TEAM = re.compile(r"[,\s]*\b(human resources|hr|people( team)?|recruiting( team)?|recruitment( team)?|careers?|talent( acquisition)?( team)?|hiring( team)?|"
                  r"campus( team)?|university|worldwide|jobs?|no[- ]?reply|do[- ]?not[- ]?reply|notifications?|team|via \w+|workday|greenhouse|lever|icims)\b", re.I)
GENERIC = {"", "no reply", "noreply", "do not reply", "workday", "greenhouse", "lever", "icims", "oracle", "ashby", "smartrecruiters", "recruiting", "careers"}
SUBJECT = (r"(?:thank you|thanks) for (?:applying|your application|your interest|your submission|submitting your application) (?:to|at|in|with|@) (.+)",
           r"(?:application|applying) (?:to|at|with|@) (.+)", r"your (.+?) application\b", r" (?:at|@) ([^@]+)$", r"^([^:|]+?)\s*[:|-] (?:thanks|thank you|application)",
           r"^(.+?) - .+ - application received")
BODY = (r"(?:career|opportunit\w+|role|position|working|opening) (?:at|with) ([A-Z][\w.&'’ ]{1,40}?)(?=[!.,;]| for | and |$)",
        r"(?:interest in|applying to|applying for a \w+ at) ([A-Z][\w.&'’ ]{1,40}?)(?=[!.,;]| for | and |$)")
ROLE = (r"(?:listed below was successfully submitted.*?job search site at any time to view your application status\.)\s*(.+?)\s+\d{6,}",
        r"following (?:role|position)s?:\s*(.+?)(?=\s+\d{6,}|\.\s|\s+Job\b|\s+What\b|$)",
        r"(?:received|submit) your application for (?:the |our )?(.+?)(?: \((?:ID|Job number|Job ID|Req)| position\b| role\b)",
        r"interest in (?:the |our )?(?:position of )?(.+?) (?:position|role)\b", r"apply for the (.+?) (?:position|role)\b",
        r"application for (?:the |our )?(.+?) (?:position|role|at)\b", r"submission to the (.+?) position\b")
NUMBER = re.compile(r"(?:job (?:number|id|req(?:uisition)?)|req(?:uisition)?(?: id)?|\bID|position id)\s*[:#]?\s*([A-Z]{0,3}-?\d{5,}[\d-]*)", re.I)
NOT_AN_APPLICATION = re.compile(r"verification code|security code|confirm your (identity|communication)|verify your email|password|complete your assessment|you have been referred|incomplete application|"
                                r"status update|application status|assessment request", re.I)
CONFIRMS = re.compile(r"successfully submitted|(?:we(?:'|’)?(?:ve| have)?|just) received your|thank(?:s| you) for (?:applying|your application|submitting|taking the time to submit|your submission|your interest|completing your application)|"
                      r"application (?:has been |was )?received|taken into careful consideration", re.I)
REJECTS = re.compile(r"not (?:been )?selected|moving forward with other|not (?:to )?(?:be )?mov(?:e|ing) forward|decided not to|unable to offer|no longer being considered|regret|pursue other candidates", re.I)


def flat(text):
    return " ".join(re.sub(r"\[[^\]]*\]\([^)]*\)|<[^>]+>|&nbsp;|[|﻿]", " ", text or "").replace("’", "'").split())


def domain(sender):
    return (sender or "").split("@")[-1].strip("> ").lower()


def is_ats(sender):
    d = domain(sender)
    return any(d == a or d.endswith("." + a) for a in ATS)


def tidy(name):
    name = re.sub(r"\s*&\s*(co|company)\b\.?", "", TEAM.sub(" ", name or ""), flags=re.I)
    name = re.sub(r"\b(for|from|at|the)\s*$|^\s*(the|hackerrank for)\b", " ", " ".join(name.split()), flags=re.I)
    return " ".join(name.split()).strip(" ,.!-|:'\"")


def company(sender, display, subject, body):
    shown = tidy(display)
    if norm(shown) not in GENERIC and "@" not in shown and len(shown) > 1:
        return shown
    m = re.match(r"^(.+?) - .+ - application received", flat(subject), re.I)
    if m:
        return tidy(m.group(1))
    for pats, text in ((SUBJECT, flat(subject)), (BODY, flat(body))):
        for p in pats:
            m = re.search(p, text, re.I if pats is SUBJECT else 0)
            got = tidy(re.sub(r"[,!]\s*" + re.escape(me.FIRST_NAME.lower() or "\x00") + r"\b.*$|\s*\(.*$", "", m.group(1), flags=re.I)) if m else ""
            if got and norm(got) not in GENERIC and len(got.split()) <= 5:
                return got
    d = domain(sender)
    if is_ats(sender):
        local = re.split(r"[+@]", sender or "")[0].strip("< ").lower()
        return local.title() if norm(local) not in GENERIC and re.fullmatch(r"[a-z]{3,20}", local) and d.startswith("myworkday") else ""
    parts = d.split(".")
    return parts[-2].title() if len(parts) >= 2 else ""


def role(subject, body):
    for text in (flat(body), flat(subject)):
        for p in ROLE:
            m = re.search(p, text, re.I)
            got = re.sub(r"^R\d{5,}\s+", "", m.group(1).strip(" .,-")) if m else ""
            if 3 < len(got) < 140 and not re.search(r"\b(opportunit|career at)", got, re.I):
                return got
    return ""


def job_number(subject, body):
    m = NUMBER.search(flat(subject)) or NUMBER.search(flat(body))
    if m:
        return m.group(1)
    m = re.search(r"(?:role|position)s?: .{3,140}? (\d{7,})\b", flat(body)) or re.search(r"\b(R\d{5,})\b", flat(body))
    return m.group(1) if m else ""


def parse(e):
    subject, body = e.get("subject", ""), e.get("body", "") or e.get("snippet", "")
    text = flat(subject + " " + body)
    kind = "rejected" if REJECTS.search(text) else "other" if NOT_AN_APPLICATION.search(subject) else "applied" if CONFIRMS.search(text) else "other"
    given = {k: " ".join(str(e.get(k) or "").split()) for k in ("company", "role")}
    name = company(e.get("sender", ""), e.get("display_name", ""), subject, body)
    title = role(subject, body)
    return {"kind": kind, "company": given["company"] or name, "role": given["role"] if given["role"] and norm(given["role"]) in norm(text) else title,
            "job_number": job_number(subject, body), "message_id": e.get("message_id", ""), "thread_id": e.get("thread_id", ""),
            "date": str(e.get("date", ""))[:10], "source": f"{e.get('display_name') or e.get('sender', '')} | {subject}"}
