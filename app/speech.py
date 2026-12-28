"""Transcribe a short grocery recording with local Whisper."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

MAX_AUDIO_BYTES = 5 * 1024 * 1024
ALLOWED_AUDIO_TYPES = {
    "audio/mp4",
    "audio/aac",
    "audio/mpeg",
    "audio/wav",
    "audio/x-wav",
    "audio/webm",
    "audio/ogg",
    "audio/x-m4a",
    "video/mp4",
    "application/octet-stream",
}

_model = None


class SpeechError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def model_dir() -> Path:
    configured = os.environ.get("WHISPER_MODEL_DIR", "").strip()
    if configured:
        return Path(configured)
    return Path("/opt/whisper")


def transcribe_audio(data: bytes, content_type: str | None = None) -> str:
    if not data:
        raise SpeechError("I didn't hear anything. Tap Talk to add items and try again.")
    if len(data) > MAX_AUDIO_BYTES:
        raise SpeechError("That recording is too long. Try a shorter grocery phrase.")
    kind = (content_type or "").split(";")[0].strip().lower()
    if kind and kind not in ALLOWED_AUDIO_TYPES:
        raise SpeechError("That recording format is not supported.")

    suffix = ".mp4"
    if "wav" in kind:
        suffix = ".wav"
    elif "webm" in kind:
        suffix = ".webm"
    elif "ogg" in kind:
        suffix = ".ogg"
    elif "mpeg" in kind:
        suffix = ".mp3"

    with tempfile.NamedTemporaryFile(prefix="meal-speech-", suffix=suffix, delete=False) as handle:
        handle.write(data)
        path = Path(handle.name)
    try:
        return _whisper_text(path)
    finally:
        path.unlink(missing_ok=True)


def load_model():
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise SpeechError("Speech transcription is not installed on this server.", 500) from exc

    global _model
    if _model is None:
        model_dir().mkdir(parents=True, exist_ok=True)
        _model = WhisperModel(
            os.environ.get("WHISPER_MODEL", "small.en"),
            device="cpu",
            compute_type=os.environ.get("WHISPER_COMPUTE_TYPE", "float32"),
            download_root=str(model_dir()),
        )
    return _model


def _whisper_text(path: Path) -> str:
    model = load_model()
    try:
        segments, _info = model.transcribe(
            str(path),
            language="en",
            beam_size=1,
            vad_filter=True,
            initial_prompt="Grocery list items and store names such as Costco.",
        )
        return " ".join(segment.text.strip() for segment in segments).strip(" .")
    except Exception as exc:
        raise SpeechError("Could not read that recording. Tap Talk to add items and try again.") from exc
