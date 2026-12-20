"""One THEME per job: what the material is about and what kind of pictures suit it.

The theme is found once (a single LLM call over all the chunks) and then steers every picture search,
so the word "security" in a cybersecurity PDF searches for a padlock icon, while the same word in a
building-site safety PDF searches for a hard hat. It works for any subject, cooking and history as much as tech.

theme = {
    "domain":   "cybersecurity",                  # the subject area, 1-4 words
    "style":    "vector",                         # photo | illustration | vector: the picture type that shows it best
    "keywords": ["security", "network", "data"],  # words that belong to the subject (match pictures, allow words like "learning")
    "avoid":    ["guard", "police"],              # the WRONG meaning: a picture tagged with one of these is never used
    "fallback": "computer code",                  # an always-on-subject search, the last resort when nothing is found
}

The backend can steer it per job with options.theme: a string ("personal finance": the LLM fills in the rest)
or an object with any of the fields above (the fields you give win).
"""
import logging
import re

from utils import ask_llm_json

log = logging.getLogger(__name__)

STYLES = ("photo", "illustration", "vector")
DEFAULT_THEME = {"domain": "general", "style": "photo", "keywords": [], "avoid": [], "fallback": "nature"}
SAMPLE_CHARS = 6000  # how much of the material the LLM reads

PROMPT = """You decide what pictures a short educational video needs. Read the material below and describe its SUBJECT AREA.

Reply with ONLY a JSON object:
{{"domain": "...", "style": "...", "keywords": ["..."], "avoid": ["..."], "fallback": "..."}}

- domain: the subject area in 1 to 4 words, e.g. "cybersecurity", "home cooking", "personal finance", "ancient history", "human anatomy".
- style: the picture type that shows this subject best:
    "photo" for physical, real-world subjects (cooking, travel, sport, nature, history, health, everyday business);
    "vector" for abstract or digital subjects that photos cannot show (software, cybersecurity, AI, data, money concepts): flat icons and diagrams;
    "illustration" for ideas that are better drawn than photographed (psychology, philosophy, fantasy, children's subjects).
- keywords: 3 to 6 single words that belong to this subject area.
- avoid: 0 to 6 single words for the WRONG meaning that pictures could show when a word is ambiguous in this subject
  (cybersecurity: "guard", "police", "soldier". Python programming: "snake". Apple the company: "fruit").
- fallback: a 1 to 3 word picture search that is always on subject and always visual (e.g. "computer code", "kitchen", "old map").
{hint}
Material:
{text}
"""


def _tokens(values, limit):
    """['Cyber security!', 'data'] -> ['cyber', 'security', 'data'] (lowercase letters only, no repeats)."""
    out = []
    for value in values if isinstance(values, list) else []:
        for word in re.sub(r"[^a-z ]", " ", str(value).lower()).split():
            if len(word) >= 2 and word not in out:
                out.append(word)
    return out[:limit]


def _phrase(value, max_words):
    words = re.sub(r"[^a-z ]", " ", str(value or "").lower()).split()
    return " ".join(words[:max_words])


def clean_theme(data) -> dict:
    """Anything the LLM (or the backend) sent -> a theme with every field valid."""
    if not isinstance(data, dict):
        return dict(DEFAULT_THEME)
    domain = _phrase(data.get("domain"), 4) or "general"
    style = data.get("style") if data.get("style") in STYLES else "photo"
    keywords = _tokens(data.get("keywords"), 6)
    avoid = [w for w in _tokens(data.get("avoid"), 6) if w not in keywords]  # a word the subject needs is never forbidden
    fallback = _phrase(data.get("fallback"), 3) or (domain if domain != "general" else "nature")
    return {"domain": domain, "style": style, "keywords": keywords, "avoid": avoid, "fallback": fallback}


def _sample(texts):
    """Equal slices of every chunk, so a long PDF is judged by all of it and not only its first pages."""
    texts = [t.strip() for t in texts if t and t.strip()]
    if not texts:
        return ""
    each = max(300, SAMPLE_CHARS // len(texts))
    return "\n\n".join(t[:each] for t in texts)[:SAMPLE_CHARS]


def detect_theme(texts, override=None) -> dict:
    """The theme for a job. Never raises: if the LLM fails the theme is neutral (photos, nothing forbidden)."""
    forced = override if isinstance(override, dict) else {}
    hint = override.strip() if isinstance(override, str) else ""

    theme = dict(DEFAULT_THEME)
    if not (forced.get("domain") and forced.get("style")):  # the backend gave everything that matters: no LLM call
        try:
            hint_line = f'The author says the subject is "{hint}": use it for the domain.\n' if hint else ""
            data = ask_llm_json(PROMPT.format(hint=hint_line, text=_sample(texts)), max_tokens=500)
            theme = clean_theme(data)
        except Exception as e:  # noqa: BLE001 - a theme is a bonus, the video is made without it
            log.warning("theme detection failed (%s: %s), using a neutral theme", type(e).__name__, e)

    if forced:
        base = dict(theme)
        if theme == DEFAULT_THEME:  # no LLM answer: do not keep the neutral "nature" fallback for a given domain
            base.pop("fallback")
        theme = clean_theme({**base, **forced})
    if hint and theme["domain"] == "general":
        theme["domain"] = _phrase(hint, 4) or "general"
    return theme
