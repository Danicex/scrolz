"""Turns beats into picture searches ("padlock", "bar chart") that fit what is said AND the subject area.

One LLM call per chunk (all beats at once, so the queries stay consistent with each other). The LLM is given the
job's THEME (create_video/theme.py) and the chunk's full text, so an ambiguous word is read in the right subject:
"security" in cybersecurity is a padlock, not a guard. It also chooses the picture type per beat: photo,
illustration, vector (flat icons and diagrams) or video.

Every query is then checked in code. Bad ones are re-asked once, and if they are still bad they are rebuilt from
the beat's own words (or the theme's fallback search), so a beat always ends up with a usable query.
"""
import json
import logging
import re

from create_video.theme import DEFAULT_THEME, clean_theme

log = logging.getLogger(__name__)

MAX_QUERY_WORDS = 4
KINDS = ("photo", "illustration", "vector", "video")
CONTEXT_CHARS = 3000

# words that can never be part of a noun-only query (articles, prepositions, pronouns, auxiliaries, common verbs)
STOP = set("""
a an the and or but if so as at by for from in into of on onto to up down out off over under with without about
is am are was were be been being do does did done have has had having will would can could should may might must
i me my we us our you your he him his she her it its they them their this that these those there here who whom
what which when where why how not no yes very just also then than too more most some any each every all
get gets got go goes going went make makes made take takes took see sees saw look looks come comes came give gives
gave know knows knew think thinks use uses used want wants need needs say says said tell tells told show shows
run runs ran walk walks walked eat eats ate drink drinks drank buy buys bought sell sells sold grow grows grew
""".split())

# real nouns that end like verbs/adverbs; everything else ending in -ing / -ed / -ly is treated as a verb or adverb
NOUN_EXCEPTIONS = set("""
building painting ceiling morning evening wedding clothing meeting feeling drawing blessing earring ring king wing
spring string thing sing swing bring sling sting cling bed red shed sled speed seed weed need breed bread hundred
family italy july lily jelly belly valley alley ally rally bully butterfly fly sly reply supply assembly gallery
""".split())

PROMPT = """You choose pictures for a short vertical educational video.

SUBJECT AREA of this video: {domain}
Default picture style: {style}
Words that belong to this subject: {keywords}
Never show anything to do with: {avoid}

The full narration of this part, so you understand what each phrase means IN THIS SUBJECT:
\"\"\"{context}\"\"\"

Below are the numbered phrases of the narration, in order. For EACH phrase give ONE picture search that shows what
is being said, read in the context of the subject area.

Hard rules for every query:
- 1 to 4 words, letters only. Concrete, visible things (nouns). No verbs, no adverbs, no pronouns, no punctuation.
- The picture must fit the SUBJECT AREA. When a word has several meanings, use the meaning of the subject area
  ("security" in cybersecurity is "padlock" or "firewall", never a guard).
- An abstract idea? Show the thing that stands for it in THIS subject, not a generic stock scene
  ("growth" in finance is "bar chart", in gardening it is "seedling").
- A phrase that names something specific (a place, object, animal, person, tool)? Show exactly that.
- type is one of "photo", "illustration", "vector" (flat icons and diagrams) or "video". Follow the default style
  unless a phrase clearly suits another. Use "video" only where real motion is the point: at most 1 phrase in 5,
  never two in a row.
- Neighbouring phrases that say different things get different queries.

Answer with JSON only, no other text, one object per phrase:
[{{"i": 0, "query": "padlock", "type": "vector"}}, ...]

Phrases:
{beats}
"""

RETRY = """These picture searches broke the rules (1-4 words, letters only, nouns only, on the subject "{domain}"):
{bad}

Give corrected searches for ONLY these phrase numbers, same JSON format, JSON only.

Phrases:
{beats}
"""


def llm_complete(prompt: str) -> str:
    """Sends the prompt to the project's LLM (utils.ask_llm). Room for ~80 beats of JSON."""
    from utils import ask_llm

    return ask_llm(prompt, max_tokens=4000)


# ---------- checks ----------
def clean(query) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", str(query).lower())).strip()


def is_noun_word(w, allow=frozenset()) -> bool:
    """Cheap check (no NLP model needed): rejects function words, common verbs, and anything that looks like
    a verb form or adverb (-ing, -ed, -ly) unless it is a known noun or a word of the subject area
    ("learning" in machine learning, "programming" in a coding course)."""
    if w in allow:
        return True
    if len(w) < 3 or w in STOP:
        return False
    if w in NOUN_EXCEPTIONS:
        return True
    return not (w.endswith("ing") or (w.endswith("ed") and len(w) > 4) or (w.endswith("ly") and len(w) > 4))


def is_noun_query(query, allow=frozenset()) -> bool:
    q = clean(query)
    words = q.split()
    return (1 <= len(words) <= MAX_QUERY_WORDS and all(is_noun_word(w, allow) for w in words)
            and q == str(query).strip().lower())


def from_text(text, allow=frozenset()) -> str:
    """Fallback with no LLM: the longest non-stop words of the beat (longer words are mostly nouns).
    Empty when the beat has none, the caller then uses the theme's fallback search."""
    words = [w for w in clean(text).split() if is_noun_word(w, allow) and len(w) > 3]
    keep = sorted(dict.fromkeys(words), key=len, reverse=True)[:2]
    ordered = [w for w in words if w in keep]
    return " ".join(dict.fromkeys(ordered))


def _parse(raw):
    raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    start, end = raw.find("["), raw.rfind("]")
    data = json.loads(raw[start:end + 1])
    return {int(d["i"]): d for d in data if isinstance(d, dict) and "i" in d and "query" in d}


def _beat_lines(beats):
    return "\n".join(f"{b['i']}: {b['text']}" for b in beats)

VIDEO_SHARE = 0.2  # at most this share of the beats may be videos


def limit_videos(items):
    """Mostly images: cap videos at VIDEO_SHARE of the beats and never put two in a row."""
    allowed = max(1, int(len(items) * VIDEO_SHARE)) if items else 0
    used, prev_video = 0, False
    for item in items:
        if item["type"] == "video" and (used >= allowed or prev_video):
            item["type"] = "image"
        if item["type"] == "video":
            used += 1
        prev_video = item["type"] == "video"
    return items

def _kind(value, default) -> str:
    """The LLM's picture type, or the theme's style for anything else (including the old "image")."""
    value = str(value or "").strip().lower()
    return value if value in KINDS else default


def _theme_block(theme):
    return {
        "domain": theme["domain"],
        "style": theme["style"],
        "keywords": ", ".join(theme["keywords"]) or "(none given)",
        "avoid": ", ".join(theme["avoid"]) or "(nothing)",
    }


def queries_for_beats(beats, theme=None, context=""):
    """[{"i", "query", "type"}] - one per beat, in beat order. Never raises.
    theme: from create_video/theme.py (None = neutral). context: the whole text of the chunk."""
    theme = clean_theme(theme) if theme else dict(DEFAULT_THEME)
    allow = frozenset(theme["keywords"]) | frozenset(theme["domain"].split())
    block = _theme_block(theme)
    context = re.sub(r"\s+", " ", str(context or "")).strip()[:CONTEXT_CHARS] or "(not available)"

    answers = {}
    try:
        answers = _parse(llm_complete(PROMPT.format(context=context, beats=_beat_lines(beats), **block)))

        bad = [b for b in beats if b["i"] not in answers or not is_noun_query(answers[b["i"]]["query"], allow)]
        if bad:
            listing = "\n".join(f"{b['i']}: {answers.get(b['i'], {}).get('query', '(missing)')}" for b in bad)
            answers.update(_parse(llm_complete(RETRY.format(domain=theme["domain"], bad=listing, beats=_beat_lines(bad)))))
    except NotImplementedError:
        log.warning("llm_complete() is not wired, building queries from the beat text")
    except Exception as e:
        log.warning("visual query LLM failed (%s: %s), building queries from the beat text", type(e).__name__, e)

    out = []
    for b in beats:
        a = answers.get(b["i"], {})
        query = clean(a.get("query", ""))
        if not is_noun_query(query, allow):
            query = from_text(b["text"], allow) or theme["fallback"]
        out.append({"i": b["i"], "query": query, "type": _kind(a.get("type"), theme["style"])})
    return limit_videos(out)
