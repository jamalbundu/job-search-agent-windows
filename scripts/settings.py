import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE = os.path.join(ROOT, "settings.json")
EXCLUDE_BASE = '\\b(senior|sr|staff|principal|lead|group|chief|director|head|vp|intern|internship|co ?op|ii|iii|iv|2|3|4|phd|ph d|architect|operator|technician|shift)\\b'
SIMPLIFY = {"name": "simplify", "url": "https://github.com/SimplifyJobs/New-Grad-Positions.git", "kind": "simplify"}
SPEEDYAPPLY = {"name": "speedyapply", "url": "https://github.com/speedyapply/2027-SWE-College-Jobs.git", "kind": "markdown", "file": "NEW_GRAD_USA.md"}
VANSHB03 = {"name": "vanshb03", "url": "https://github.com/vanshb03/New-Grad-2027.git", "kind": "markdown", "file": "README.md"}

PRESETS = {
    "software engineering": {
        "role_family": "software engineering",
        "role_title": "software engineer",
        "titles_include": 'software (engineer|developer|development|dev engineer)|\\bsoftware\\b.*\\bengineer|\\bengineer\\b.*\\bsoftware\\b|\\bsde\\b|\\bswe\\b|back[- ]?end|full[- ]?stack|\\bdata (platform |infrastructure )?engineer|\\b(ai|ml|machine learning|artificial intelligence|genai|applied ai)\\b[ /-]*(\\w+ )?engineer|application(s)? (developer|engineer)',
        "titles_exclude": EXCLUDE_BASE.replace("lead|", "lead|manager|"),
        "simplify_section": "Software Engineering",
        "lca_titles": r"software (engineer|developer|development)|\bsde\b|\bswe\b|computer programmers|web developers",
        "lead_title": "engineering manager",
        "team_titles": r"engineer|engineering|developer|software|\bswe\b|\bsre\b|infrastructure|platform|architect|machine learning|\bml\b|data scien",
        "focus_areas": [
            ["AI/ML", r"\b(ai|ml|machine learning|genai|generative|agents?|llm|data science)\b", r"\b(ai|ml|machine learning|data science|genai|agent)"],
            ["infrastructure/tools", r"infrastructure|tools|platform|systems|c\+\+|datacenter|cloud|reliab", r"infrastructure|tool|platform|system|cloud|devops|reliab"],
            ["data", r"\bdata\b", r"\bdata\b"],
            ["frontend/full-stack", r"front|full|web|mobile", r"front|full|web|mobile|\bui\b"],
        ],
        "sources": [SIMPLIFY, SPEEDYAPPLY, VANSHB03],
    },
    "product management": {
        "role_family": "product management",
        "role_title": "product manager",
        "titles_include": r"\bproduct (manager|management|owner|operations|analyst|specialist|strategy)\b|\bassociate product\b(?! engineer)|\bapm\b|\btechnical (product|program) manager\b|\bproduct associate\b",
        "titles_exclude": EXCLUDE_BASE,
        "simplify_section": "Product Management",
        "lca_titles": r"product (manager|management)|management analysts|project management specialists",
        "lead_title": "product lead",
        "team_titles": r"product|program",
        "focus_areas": [],
        "sources": [SIMPLIFY],
    },
    "data and analytics": {
        "role_family": "data and analytics",
        "role_title": "data analyst",
        "titles_include": r"\bdata (analyst|scientist|engineer|science)\b|\bbusiness (intelligence|analyst)\b|\banalytics\b|\bmachine learning\b|\bbi (analyst|developer|engineer)\b",
        "titles_exclude": EXCLUDE_BASE,
        "simplify_section": "Data Science, AI & Machine Learning",
        "lca_titles": r"data (scientist|analyst|engineer)|business intelligence|operations research analysts|statisticians|data science",
        "lead_title": "analytics manager",
        "team_titles": r"data|analytics|analyst|scientist|business intelligence|machine learning",
        "focus_areas": [],
        "sources": [SIMPLIFY, SPEEDYAPPLY, VANSHB03],
    },
}

DEFAULTS = {
    "first_name": "",
    "last_name": "",
    "pronouns": "they",
    "apps_email": "",
    "outreach_email": "",
    "outreach_connector": "",
    "phone": "",
    "linkedin": "",
    "school": "",
    "school_short": "",
    "school_domain": "",
    "grad_year": "",
    "intro_line": "",
    "title_line": "",
    "degree_line": "",
    "brand_color": "#1F4E79",
    "timezone": "America/New_York",
    "vault_path": "~/JobSearch",
    "past_employers": [],
    "affiliations": [],
    "company_aliases": {},
    "role_family": "",
    "role_title": "",
    "level_label": "new grad or early career",
    "titles_include": r"(?!x)x",
    "titles_exclude": EXCLUDE_BASE,
    "simplify_section": "",
    "lca_titles": r"(?!x)x",
    "lead_title": "team lead",
    "team_titles": r"(?!x)x",
    "focus_areas": [],
    "sources": [SIMPLIFY],
    "top_cities": ["Remote"],
    "pay_tier_high": 120000,
    "pay_tier_mid": 90000,
    "pay_floor": 60000,
    "pay_ceiling": 400000,
    "apollo_daily_credits": 0,
    "firecrawl_monthly_credits": 0,
    "outreach_enabled": False,
    "daily_email_ceiling": 10,
    "company_day_cap": 2,
    "run_time": "06:00",
    "draft_budget_usd": 500,
    "send_start": "08:00",
    "send_end": "13:00",
    "affiliation_check": False,
    "auto_queue": False,
    "split_first_emails": False,
    "season_start": "2000-01-01",
    "contact_skip_titles": "benefits|payroll|sales|account exec|marketing|people partner|hrbp|compensation|\\boperations\\b|\\bgtm\\b",
}


def load():
    data = dict(DEFAULTS)
    if os.path.exists(FILE):
        data.update(json.load(open(FILE, encoding="utf-8")))
    return data


def configured():
    return os.path.exists(FILE)


SETTINGS = load()


def get(key):
    return SETTINGS[key]


def save(updates):
    data = json.load(open(FILE, encoding="utf-8")) if os.path.exists(FILE) else {}
    data.update(updates)
    tmp = FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, FILE)
    SETTINGS.update(updates)
