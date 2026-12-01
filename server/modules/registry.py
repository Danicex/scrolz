"""The list of optional modules, what each one needs, and how an upload request becomes a plan.

Adding a module later = add a field to ModulesRequest, a line in SPECS, a folder under modules/
with a tasks.py (see modules/quiz for the smallest example), and list it in celery_app.py.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from pydantic import BaseModel, ConfigDict, ValidationError

INGEST_WEIGHT = 10   # share of the progress bar: pdf -> chunks -> summary
STORAGE_WEIGHT = 5   # share of the progress bar: upload to R2 + cleanup


class ModulesRequest(BaseModel):
    """The `modules` object the app sends with the upload."""

    model_config = ConfigDict(extra="forbid")  # a typo like "flashcards" is an error, not silently ignored

    tts: bool = False
    video: bool = False
    podcast: bool = False
    quiz: bool = False
    flashcard: bool = False


# what the app got before modules existed: used when the upload has no `modules` field
LEGACY_DEFAULT = ModulesRequest(tts=True, video=True, quiz=True)


@dataclass(frozen=True)
class ModuleSpec:
    name: str
    task: str                       # celery task name, see modules/<name>/tasks.py
    weight: int                     # share of the progress bar
    requires: Tuple[str, ...] = ()  # modules that must finish first


SPECS: Dict[str, ModuleSpec] = {
    "quiz": ModuleSpec("quiz", "modules.quiz.run", 10),
    "flashcard": ModuleSpec("flashcard", "modules.flashcard.run", 10),
    "tts": ModuleSpec("tts", "modules.tts.run", 25),
    "podcast": ModuleSpec("podcast", "modules.podcast.run", 20),
    "video": ModuleSpec("video", "modules.video.run", 60, requires=("tts",)),  # the video is built on the voice-over
}
ORDER = ("quiz", "flashcard", "tts", "podcast", "video")  # order they are started in


@dataclass
class Plan:
    requested: List[str]
    run: List[str]                                   # requested + whatever they need
    auto_enabled: List[str] = field(default_factory=list)  # needed by something requested, but not asked for
    has_ingest: bool = True

    def weights(self) -> Dict[str, int]:
        w = {"ingest": INGEST_WEIGHT} if self.has_ingest else {}
        w.update({m: SPECS[m].weight for m in self.run})
        w["storage"] = STORAGE_WEIGHT
        return w

    def to_dict(self) -> dict:
        return {
            "requested": self.requested,
            "auto_enabled": self.auto_enabled,
            "run": self.run,
            "weights": self.weights(),
        }

    def summary(self) -> dict:
        """What the API tells the app."""
        return {"requested": self.requested, "auto_enabled": self.auto_enabled, "run": self.run}


def parse_modules(raw: Optional[str]) -> ModulesRequest:
    """The upload is multipart, so the object arrives as a JSON string in a form field.
    No field (or an empty one) = the old behaviour."""
    if raw is None or not raw.strip():
        return LEGACY_DEFAULT
    try:
        return ModulesRequest.model_validate_json(raw)
    except ValidationError as e:
        raise ValueError(f"bad `modules` object: {e.errors()[0]['msg']} ({e.errors()[0]['loc']})") from e


def make_plan(req: ModulesRequest, already_done: Optional[Set[str]] = None, has_ingest: bool = True) -> Plan:
    """already_done: modules whose output already exists on the project (used when re-running on an old project)."""
    already_done = already_done or set()
    requested = [m for m in ORDER if getattr(req, m)]
    if not requested:
        raise ValueError("Pick at least one module (tts, video, podcast, quiz, flashcard).")

    run = set(requested)
    todo = list(requested)
    while todo:  # pull in requirements, and their requirements
        for need in SPECS[todo.pop()].requires:
            if need not in run and need not in already_done:
                run.add(need)
                todo.append(need)

    ordered = [m for m in ORDER if m in run]
    return Plan(
        requested=requested,
        run=ordered,
        auto_enabled=[m for m in ordered if m not in requested],
        has_ingest=has_ingest,
    )
