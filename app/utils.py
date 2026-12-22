from datetime import datetime
from urllib.parse import urlsplit

from pytz import timezone

from app.config import PLAN_LIMITS, FREE_KEYWORD_LIMIT


def keyword_limit(plan):
    """Returns the max keywords allowed. None = unlimited."""
    if not plan:
        return FREE_KEYWORD_LIMIT
    return PLAN_LIMITS.get(plan, FREE_KEYWORD_LIMIT)


def new_york_today():
    """Today's date in New York (the server runs in UTC)."""
    return datetime.now(timezone("America/New_York")).date()


def format_currency(value):
    """Formats a numeric value as USD (e.g. $1,234.56)."""
    if value is None:
        return "N/A"
    try:
        return f"${float(value):,.2f}"
    except Exception:
        return "N/A"


def safe_url(url):
    """Returns url if it is absolute http(s), otherwise "".

    Links come from SAM.gov; escaping alone would still let a javascript:
    link through.
    """
    try:
        parsed = urlsplit(str(url or "").strip())
    except ValueError:
        return ""
    return parsed.geturl() if parsed.scheme in ("http", "https") and parsed.netloc else ""


def csv_safe(value):
    """Text for a CSV cell that Excel/Sheets won't run as a formula.

    A cell starting with one of these characters is treated as a formula, so
    a title like =HYPERLINK(...) would run. A leading ' makes it plain text.
    """
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else text


def slack_escape(value):
    """Escapes the three characters Slack uses for links and mentions."""
    return str(value or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# Legacy aliases for backwards compat during migration
limite_palavras = keyword_limit
formatar_moeda = format_currency
