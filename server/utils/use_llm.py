import logging
from functools import lru_cache

import openai

import config  # loads .env

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_client():
    # created on first use, so importing this file never needs the key
    return openai.OpenAI()  # reads OPENAI_API_KEY


def ask_llm(prompt):
    """Used by the AI chat. Summary, quiz, podcast and visuals are made by the video worker now."""
    reply = get_client().chat.completions.create(
        model=config.LLM_MODEL,
        max_completion_tokens=1500,
        messages=[{"role": "user", "content": prompt}],
    )
    return reply.choices[0].message.content
