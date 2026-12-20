import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

# temporary folders for the whole test run; set BEFORE config is imported
os.environ["OUTPUT_DIR"] = tempfile.mkdtemp(prefix="pipeline_test_")
os.environ["VOICE_MODELS_DIR"] = tempfile.mkdtemp(prefix="pipeline_models_")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def sine_mp3(tmp_path):
    """A 6 second mp3 (a tone), standing in for a voice-over."""
    path = tmp_path / "voice.mp3"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=6",
         "-c:a", "libmp3lame", "-b:a", "64k", str(path)],
        check=True,
    )
    return str(path)
