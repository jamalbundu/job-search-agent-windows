import os
import re

import settings


def _g(key, default=""):
    v = settings.SETTINGS.get(key, default)
    return default if v is None else v


FIRST_NAME = str(_g("first_name")).strip()
LAST_NAME = str(_g("last_name")).strip()
FIRST = FIRST_NAME or "the user"
NAME = f"{FIRST_NAME} {LAST_NAME}".strip() or "the user"
APPS = str(_g("apps_email")).strip().lower()
OUTREACH = str(_g("outreach_email")).strip().lower()
ACCOUNTS = tuple(a for a in (OUTREACH, APPS) if a)
SELF = set(ACCOUNTS)
CONNECTOR = str(_g("outreach_connector")).strip()
PHONE = str(_g("phone")).strip()
LINKEDIN = str(_g("linkedin")).strip().removeprefix("https://").removeprefix("www.")
SCHOOL = str(_g("school")).strip()
SCHOOL_SHORT = str(_g("school_short")).strip() or SCHOOL
SCHOOL_DOMAIN = str(_g("school_domain")).strip().lower()
GRAD_YEAR = str(_g("grad_year")).strip()
INTRO = str(_g("intro_line")).strip()
TITLE_LINE = str(_g("title_line")).strip()
DEGREE_LINE = str(_g("degree_line")).strip()
BRAND_COLOR = _g("brand_color") if re.fullmatch(r"#[0-9a-fA-F]{6}", str(_g("brand_color"))) else "#1F4E79"
ROLE_FAMILY = str(_g("role_family")).strip() or "entry-level"
ROLE_TITLE = str(_g("role_title")).strip() or "team member"
LEVEL = str(_g("level_label")).strip() or "entry-level"
PAST_EMPLOYERS = [str(e).strip() for e in _g("past_employers", []) if str(e).strip()]
AFFILIATIONS = [str(o).strip() for o in _g("affiliations", []) if str(o).strip()]
MAIN_ORG = AFFILIATIONS[0] if AFFILIATIONS else ""
TIMEZONE = str(_g("timezone")).strip() or "America/New_York"
VAULT = os.path.expanduser(str(_g("vault_path")).strip() or "~/JobSearch")
VAULT_NAME = os.path.basename(VAULT.rstrip("/\\")) or "JobSearch"
SCHOOL_RX = "|".join(x for x in (r"\b" + re.escape(SCHOOL_SHORT.lower()) + r"\b" if SCHOOL_SHORT else "", re.escape(SCHOOL.lower()) if SCHOOL else "") if x) or "(?!x)x"


def org_rx(names):
    parts = [re.escape(n.lower()) for n in names if n]
    return "|".join(parts) if parts else "(?!x)x"


def compact(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())
