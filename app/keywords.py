"""How a client's keyword matches a title: one rule for the SQL searches and the scores."""
import re

# A longer keyword matches anywhere, so "security" finds "Cybersecurity".
# Short ones also appear by chance inside other words, so they need word limits
# (lengths count letters and digits only):
WHOLE_WORD_MAX = 3   # "IT" finds "IT support", not "SWITCH" or "FACILITY"
WORD_START_MAX = 5   # "port" finds "Portable", not "Support"


def _letters(word):
    return sum(char.isalnum() for char in word)


def keyword_pattern(keyword):
    """
    Regex for one keyword, or None if it is blank. Match it ignoring case.

    Only uses syntax that means the same in Python and in Postgres (`~*`).
    In a phrase, the first and last words set the limits on each side, and any
    spaces or punctuation may separate the words.
    """
    words = keyword.split()
    if not words:
        return None
    first, last = words[0], words[-1]

    pattern = "[^A-Za-z0-9]+".join(re.escape(word) for word in words)
    # No limit next to a symbol, so ".NET" is still found in "ASP.NET".
    if _letters(first) <= WORD_START_MAX and first[0].isalnum():
        pattern = "(?<![A-Za-z0-9])" + pattern
    if _letters(last) <= WHOLE_WORD_MAX and last[-1].isalnum():
        pattern += "(?![A-Za-z0-9])"
    return pattern


def keyword_patterns(keywords):
    """Patterns for a query: `objeto ~* ANY(%s)`. An empty list matches nothing."""
    return [p for p in map(keyword_pattern, keywords) if p]


def keyword_matches(keyword, text):
    pattern = keyword_pattern(keyword)
    return bool(pattern and re.search(pattern, text or "", re.IGNORECASE))
