"""Speech to text on this computer with Whisper, so dictation works in every browser and offline.

The browser records the microphone (MediaRecorder, usually WebM/Opus) and posts the clip here.
ffmpeg turns it into 16 kHz mono samples and Whisper writes the text. The model loads on first
use (openai/whisper-base, about 290 MB, downloaded once into the Hugging Face cache).
"""
from __future__ import annotations

import os
import shutil
import subprocess
from threading import Lock

import numpy as np

from .log import get_logger

log = get_logger("speech")
MODEL = os.environ.get("WESLA_WHISPER_MODEL", "openai/whisper-base")
# English by default (Wesla's answer models are English); set WESLA_WHISPER_LANGUAGE=auto to detect the language
LANGUAGE = os.environ.get("WESLA_WHISPER_LANGUAGE", "english")
_lock = Lock()
_pipe = None


BLOCKED = ("No sound reached WESLA: the microphone is blocked or muted. The Claude app's browser pane "
           "blocks microphones, so open http://127.0.0.1:7860 in Chrome or Edge to dictate. Elsewhere, check "
           "the browser's microphone permission and that Windows isn't muting the input.")


class SpeechError(RuntimeError):
    pass


def decode(audio: bytes) -> np.ndarray:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SpeechError("Dictation needs ffmpeg. Install it with: winget install Gyan.FFmpeg")
    run = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
                          "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"],
                         input=audio, capture_output=True, timeout=60)
    if run.returncode != 0:
        raise SpeechError("The recording could not be read. Try again.")
    return np.frombuffer(run.stdout, dtype=np.float32)


def _model():
    global _pipe
    if _pipe is None:
        from transformers import pipeline
        log.info("loading speech model %s", MODEL)
        _pipe = pipeline("automatic-speech-recognition", model=MODEL, device="cpu")
    return _pipe


def transcribe(audio: bytes, language: str | None = LANGUAGE) -> str:
    samples = decode(audio)
    seconds = samples.size / 16000
    rms = float(np.sqrt(np.mean(samples ** 2))) if samples.size else 0.0
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    log.info("clip: %d bytes, %.1f s, loudness rms=%.4f peak=%.3f", len(audio), seconds, rms, peak)
    if samples.size < 16000 * 0.3:
        return ""
    if peak < 0.001:
        # exact digital silence: the browser gave a blocked or muted microphone, not a quiet room
        raise SpeechError(BLOCKED)
    if rms < 0.0008:
        raise SpeechError("Your voice was too quiet to make out. Speak closer to the microphone, or raise "
                          "the input volume in Windows Settings > System > Sound > Input.")
    if peak < 0.5:
        samples = samples * (0.5 / peak)            # quiet laptop microphones: bring the level up for Whisper
    with _lock:
        pipe = _model()
        kwargs = {"task": "transcribe"}
        if language and language != "auto":
            kwargs["language"] = language
        long_clip = samples.size > 16000 * 29          # chunking only for clips longer than Whisper's 30 s window
        out = pipe({"raw": samples, "sampling_rate": 16000}, generate_kwargs=kwargs,
                   **({"chunk_length_s": 30, "batch_size": 4} if long_clip else {}))
    text = " ".join(str(out.get("text", "")).split())
    log.info("whisper heard %d words", len(text.split()))
    # Whisper's well-known filler on near-silent clips
    if text.lower().strip(" .!") in {"you", "thank you", "thanks for watching", "bye"}:
        text = ""
    if not text:
        raise SpeechError("I heard sound but no clear words. Speak a little slower and closer to the microphone.")
    return text


def warm_up() -> None:
    """Load the model in the background at start-up, so the first dictation is quick."""
    def load():
        try:
            with _lock:
                _model()
        except Exception as e:      # dictation then reports the problem when used
            log.warning("speech model not loaded: %s", e)
    import threading
    threading.Thread(target=load, name="whisper-warm-up", daemon=True).start()
