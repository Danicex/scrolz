"""Theme detection, theme-aware picture searches, tag ranking and the fallback ladder.
No keys or network: the LLM and Pixabay are replaced by fakes.   Run:  pytest -q tests/test_visuals.py
"""
import os

import pytest
from PIL import Image

import config
import create_video
from create_video import get_visuals as gv
from create_video import theme as theme_mod
from create_video import visual_queries as vq

CYBER = {"domain": "cybersecurity", "style": "vector", "keywords": ["security", "network", "learning"],
         "avoid": ["guard", "police"], "fallback": "computer code"}


# ------------------------------------------------------------------ theme
def test_clean_theme_repairs_bad_data():
    assert theme_mod.clean_theme(None) == theme_mod.DEFAULT_THEME
    t = theme_mod.clean_theme({
        "domain": "Home Cooking!!", "style": "cartoon", "keywords": ["Pan", "oven", "pan"],
        "avoid": ["oven", "Cow"], "fallback": "",
    })
    assert t["domain"] == "home cooking"
    assert t["style"] == "photo"  # an unknown style becomes a photo
    assert t["keywords"] == ["pan", "oven"]
    assert t["avoid"] == ["cow"]  # a word the subject needs can never be forbidden
    assert t["fallback"] == "home cooking"


def test_detect_theme_reads_all_chunks_and_uses_hint(monkeypatch):
    seen = {}

    def fake(prompt, **kw):
        seen["prompt"] = prompt
        return {"domain": "", "style": "vector", "keywords": ["data"], "avoid": [], "fallback": "chart"}

    monkeypatch.setattr(theme_mod, "ask_llm_json", fake)
    t = theme_mod.detect_theme(["first chunk about money", "last chunk about taxes"], "personal finance")
    assert "first chunk" in seen["prompt"] and "last chunk" in seen["prompt"]  # the whole material, not the first page
    assert 'subject is "personal finance"' in seen["prompt"]
    assert t["domain"] == "personal finance" and t["style"] == "vector"  # the hint fills an empty domain


def test_detect_theme_override_object_skips_the_llm(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the LLM must not be called when the backend gave domain and style")

    monkeypatch.setattr(theme_mod, "ask_llm_json", boom)
    t = theme_mod.detect_theme(["text"], {"domain": "gardening", "style": "photo", "avoid": ["zoo"]})
    assert t["domain"] == "gardening" and t["avoid"] == ["zoo"] and t["fallback"] == "gardening"


def test_detect_theme_survives_llm_failure(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("openai down")

    monkeypatch.setattr(theme_mod, "ask_llm_json", boom)
    assert theme_mod.detect_theme(["text"]) == theme_mod.DEFAULT_THEME


# ------------------------------------------------------------------ queries
BEATS = [
    {"i": 0, "text": "Security protects your data"},
    {"i": 1, "text": "Machine learning spots attacks"},
    {"i": 2, "text": "Go to it"},
]


def test_queries_carry_theme_and_context_and_pick_types(monkeypatch):
    prompts = []

    def fake_llm(prompt):
        prompts.append(prompt)
        return ('[{"i": 0, "query": "padlock", "type": "vector"},'
                ' {"i": 1, "query": "machine learning", "type": "image"},'
                ' {"i": 2, "query": "running fast", "type": "video"}]')

    monkeypatch.setattr(vq, "llm_complete", fake_llm)
    out = vq.queries_for_beats(BEATS, CYBER, "Security protects your data. Machine learning spots attacks.")

    first = prompts[0]
    assert "cybersecurity" in first and "guard, police" in first  # theme in the prompt
    assert "Machine learning spots attacks" in first  # the chunk's full text, for context
    assert out[0] == {"i": 0, "query": "padlock", "type": "vector"}
    # "learning" would normally be rejected as a verb form, but it is a word of the subject
    assert out[1] == {"i": 1, "query": "machine learning", "type": "vector"}  # "image" -> the theme's style
    # "running fast" breaks the noun rule twice, and "Go to it" has no usable noun: the theme's fallback search
    assert out[2]["query"] == "computer code"
    assert len(prompts) == 2  # the retry for the bad query happened once


def test_queries_without_theme_or_llm_still_work(monkeypatch):
    def boom(prompt):
        raise RuntimeError("no llm")

    monkeypatch.setattr(vq, "llm_complete", boom)
    out = vq.queries_for_beats([{"i": 0, "text": "Mountains and rivers"}, {"i": 1, "text": "Go to it"}])
    assert out[0]["query"] == "mountains rivers" and out[0]["type"] == "photo"
    assert out[1]["query"] == "nature"  # neutral fallback


# ------------------------------------------------------------------ ranking and ladder
def hit(i, tags):
    return {"id": i, "tags": tags, "largeImageURL": f"http://img/{i}.png"}


def test_rank_drops_avoid_words_and_prefers_matching_tags():
    hits = [
        hit(1, "security guard, uniform"),  # forbidden by the theme
        hit(2, "city, night"),  # no match
        hit(3, "padlock, locks, cyber security"),  # matches "padlock" (plural-insensitive) and a keyword
        hit(4, "lock, key"),
    ]
    ranked = gv.rank(hits, "padlock lock", CYBER)
    assert [h["id"] for h in ranked] == [3, 4, 2]


def test_attempts_ladder():
    idea = {"i": 0, "query": "cyber security", "type": "video"}
    assert gv.attempts(idea, CYBER) == [
        ("cyber security", "video"),
        ("cyber security", "vector"),  # same words as a picture in the theme's style
        ("security", "vector"),  # last word only
        ("computer code", "vector"),  # the theme's fallback
    ]
    one_word = gv.attempts({"i": 0, "query": "padlock", "type": "photo"}, CYBER)
    assert one_word == [("padlock", "photo"), ("padlock", "vector"), ("computer code", "vector")]


# ------------------------------------------------------------------ get_visuals end to end
@pytest.fixture
def fake_pixabay(monkeypatch, tmp_path):
    calls = []

    def fake_get(url, params):
        calls.append((url, dict(params)))
        table = {
            "padlock": [hit(1, "security guard, man"), hit(2, "padlock, lock, cyber security")],
            "computer code": [hit(3, "code, computer")],
        }
        return {"hits": table.get(params["q"], [])}

    def fake_download(url, path):
        Image.new("RGB", (8, 8), "white").save(path)

    monkeypatch.setattr(gv, "PIXABAY_API_KEY", "key")
    monkeypatch.setattr(gv, "SEARCH_INTERVAL", 0)
    monkeypatch.setattr(gv, "ASSETS_DIR", str(tmp_path / "assets"))
    monkeypatch.setattr(gv, "pixabay_get", fake_get)
    monkeypatch.setattr(gv, "download", fake_download)
    return calls


def test_get_visuals_picks_on_subject_pictures_and_walks_the_ladder(monkeypatch, fake_pixabay):
    ideas = [
        {"i": 0, "query": "padlock", "type": "vector"},
        {"i": 1, "query": "padlock", "type": "vector"},  # same search again
        {"i": 2, "query": "unknown thing", "type": "video"},  # nothing for this one anywhere but the fallback
    ]
    monkeypatch.setattr(gv, "queries_for_beats", lambda beats, theme, context: ideas)

    saved = gv.get_visuals([{"i": i, "text": "x"} for i in range(3)], "job_chunk", "vertical", CYBER, "ctx")

    assert set(saved) == {0, 1, 2}
    assert all(os.path.isfile(p) for p in saved.values())
    # beat 0 skipped the security-guard hit: the only usable hit is #2, so beats 0 and 1 share one file
    assert saved[0] == saved[1]
    first_url, first_params = fake_pixabay[0]
    assert first_params["image_type"] == "vector" and first_params["q"] == "padlock"
    # beat 2: video (none) -> vector (none) -> "thing" (none) -> the theme's fallback "computer code"
    queries = [(u.endswith("videos/"), p["q"], p.get("image_type")) for u, p in fake_pixabay]
    assert (True, "unknown thing", None) in queries
    assert (False, "unknown thing", "vector") in queries
    assert (False, "computer code", "vector") in queries
    assert saved[2].endswith("beat_2.png")


def test_get_visuals_without_key_returns_nothing(monkeypatch):
    monkeypatch.setattr(gv, "PIXABAY_API_KEY", "")
    assert gv.get_visuals([{"i": 0, "text": "x"}], "a") == {}


# ------------------------------------------------------------------ the theme is found once per job
def test_theme_is_found_once_and_shared(monkeypatch):
    calls = []
    monkeypatch.setattr(create_video, "detect_theme", lambda texts, override: calls.append((texts, override)) or CYBER)
    shared = {"texts": ["one", "two"]}

    def ctx(key):
        return create_video.ChunkContext("job", key, {"text": key}, {"theme": "cyber"}, shared)

    monkeypatch.setattr(config, "PIXABAY_API_KEY", "")
    assert create_video._theme(ctx("chunk_1")) is None and calls == []  # no key: no LLM call needed

    monkeypatch.setattr(config, "PIXABAY_API_KEY", "key")
    assert create_video._theme(ctx("chunk_1")) == CYBER
    assert create_video._theme(ctx("chunk_2")) == CYBER
    assert calls == [(["one", "two"], "cyber")]  # one call, all the job's texts, the backend's override
