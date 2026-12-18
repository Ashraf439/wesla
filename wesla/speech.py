"""Speech to text on this computer, live while the user speaks.

The page sends the microphone as 16 kHz mono samples every half second (/api/speech/...). WESLA writes what
it has heard so far with a fast model (Whisper base, faster-whisper int8: about 0.7 s for 12 s of speech on
a laptop CPU), so the words appear as they are spoken. When the speaker pauses, that phrase is written again
with a more accurate model (Whisper small) and its spelling checked, and it no longer changes.

- Quiet voices: each phrase is brought up to a clear level before Whisper hears it; the pause detector
  measures the room's own noise, so a soft voice still counts as speech.
- Words WESLA's users say often (AI, ChatGPT, Python, ...) and the sentence so far are given to Whisper as
  a hint, which fixes mishearings like "A1" for "AI".
- Without faster-whisper, recorded clips still work through the transformers pipeline (/api/transcribe).

Models download once into the Hugging Face cache (base about 145 MB, small about 480 MB).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from uuid import uuid4

import numpy as np

from .log import get_logger

log = get_logger("speech")
RATE = 16000
LIVE_MODEL = os.environ.get("WESLA_SPEECH_LIVE_MODEL", "base")
FINAL_MODEL = os.environ.get("WESLA_SPEECH_MODEL", "small")
FALLBACK_MODEL = os.environ.get("WESLA_WHISPER_MODEL", "openai/whisper-base")
# English by default (Wesla's answer models are English); set WESLA_WHISPER_LANGUAGE=auto to detect the language
LANGUAGE = os.environ.get("WESLA_WHISPER_LANGUAGE", "english")
VOCABULARY = ("AI, ChatGPT, OpenAI, Gemini, Claude, LLM, WESLA, Ollama, Python, JavaScript, React, HTML, CSS, API, "
              "SQL, Excel, PowerPoint, PDF, CSV, GitHub, Wi-Fi, YouTube.")
PAUSE_S = 0.6            # this much quiet ends a phrase
MAX_PHRASE_S = 18        # a phrase longer than this is cut at its quietest point
MAX_SESSION_S = 600
FILLERS = {"you", "thank you", "thanks for watching", "bye", "thank you for watching", "so", "okay"}

BLOCKED = ("No sound reached WESLA: the microphone is blocked or muted. The Claude app's browser pane "
           "blocks microphones, so open http://127.0.0.1:7860 in Chrome or Edge to dictate. Elsewhere, check "
           "the browser's microphone permission and that Windows isn't muting the input.")

_lock = threading.Lock()          # one model run at a time: they share the CPU
_models: dict[str, object] = {}
_pipe = None


class SpeechError(RuntimeError):
    pass


def fast_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except ImportError:
        return False


def _whisper(size: str):
    if size not in _models:
        from faster_whisper import WhisperModel
        log.info("loading speech model whisper-%s (faster-whisper, int8)", size)
        threads = max(2, (os.cpu_count() or 4) // 2)
        _models[size] = WhisperModel(size, device="cpu", compute_type="int8", cpu_threads=threads)
    return _models[size]


def _language() -> str | None:
    if not LANGUAGE or LANGUAGE == "auto":
        return None
    return {"english": "en"}.get(LANGUAGE.lower(), LANGUAGE[:2].lower())


def louder(samples: np.ndarray) -> np.ndarray:
    """Bring a quiet voice up to a clear level (never the room noise alone: callers check for speech first)."""
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    if 0.0005 < peak < 0.6:
        samples = samples * min(0.9 / peak, 60.0)
    return np.clip(samples, -1.0, 1.0).astype(np.float32)


def _clean(text: str) -> str:
    text = " ".join(text.split())
    return "" if text.lower().strip(" .!?,") in FILLERS else text


def write(samples: np.ndarray, size: str, context: str = "") -> str:
    """Speech to text with one faster-whisper model."""
    prompt = VOCABULARY + (" " + context[-200:] if context else "")
    with _lock:
        segments, _ = _whisper(size).transcribe(
            louder(samples), language=_language(), beam_size=1 if size == LIVE_MODEL else 3,
            initial_prompt=prompt, condition_on_previous_text=False, vad_filter=False,
            no_speech_threshold=0.6, without_timestamps=True)
        text = " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.8)
    return _clean(text)


# ---------- finding the pauses ----------
FRAME = int(RATE * 0.03)


def frame_levels(samples: np.ndarray) -> np.ndarray:
    n = samples.size // FRAME
    if not n:
        return np.zeros(0)
    frames = samples[: n * FRAME].reshape(n, FRAME)
    return np.sqrt(np.mean(frames ** 2, axis=1))


def speech_frames(levels: np.ndarray, floor: float) -> np.ndarray:
    """Which 30 ms frames hold speech: clearly above the room's own noise, however soft the voice."""
    threshold = max(floor * 2.5, 0.0012)
    return levels > threshold


class Live:
    """One dictation: the audio so far, the phrases already written, and the one being spoken."""

    def __init__(self):
        self.id = uuid4().hex
        self.audio = np.zeros(0, dtype=np.float32)
        self.done_at = 0                    # samples before this are in self.phrases
        self.phrases: list[str] = []
        self.interim = ""
        self.loudest = 0.0
        self.floor = None                   # the room's noise level, learnt as the user speaks
        self.started = self.touched = time.time()
        self.lock = threading.Lock()
        self.changes: list[dict] = []       # spelling corrections made, for the page to show

    def text(self) -> str:
        return " ".join(p for p in self.phrases if p)

    def add(self, pcm: bytes) -> None:
        samples = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float32) / 32768
        self.audio = np.concatenate([self.audio, samples])
        if samples.size:
            self.loudest = max(self.loudest, float(np.max(np.abs(samples))))
        self.touched = time.time()

    def _floor(self, levels: np.ndarray) -> float:
        if levels.size:
            quiet = float(np.percentile(levels, 15))
            self.floor = quiet if self.floor is None else min(self.floor * 1.02, max(quiet, self.floor * 0.9))
        return self.floor or 0.0

    def _commit(self, end: int, keep: set[str]) -> None:
        piece = self.audio[self.done_at:end]
        levels = frame_levels(piece)
        speaking = speech_frames(levels, self.floor or 0.0) if levels.size else levels
        if levels.size and speaking.sum() >= 5:                                      # at least 0.15 s of speech
            first, last = int(np.argmax(speaking)), int(np.nonzero(speaking)[0][-1])
            piece = piece[max(0, first * FRAME - int(RATE * 0.2)):(last + 1) * FRAME + int(RATE * 0.25)]   # without the quiet around it
            text = write(piece, FINAL_MODEL if piece.size > RATE * 0.8 else LIVE_MODEL, self.text())
            from . import spelling
            if text and spelling.available() and "*" not in keep:        # "*": the user turned spelling off
                text, changes = spelling.correct(text, keep)
                self.changes += changes
            if text:
                self.phrases.append(text)
        self.done_at = end
        self.interim = ""

    def update(self, keep: set[str] = frozenset()) -> dict:
        """Write what's new: finish phrases that ended in a pause, and the one still being spoken."""
        with self.lock:
            tail = self.audio[self.done_at:]
            levels = frame_levels(tail)
            floor = self._floor(frame_levels(self.audio[-RATE * 10:]))
            speaking = speech_frames(levels, floor)
            if speaking.any():
                last = int(np.nonzero(speaking)[0][-1])
                quiet_after = (levels.size - 1 - last) * 0.03
                if quiet_after >= PAUSE_S:
                    self._commit(self.done_at + (last + 1) * FRAME + int(RATE * 0.25), keep)
                elif tail.size > RATE * MAX_PHRASE_S:
                    window = levels[int(levels.size * 0.6):]       # cut at the quietest moment near the end
                    cut = int(levels.size * 0.6) + int(np.argmin(window))
                    self._commit(self.done_at + cut * FRAME, keep)
                elif speaking.sum() >= 4:
                    first = int(np.argmax(speaking))
                    self.interim = write(tail[max(0, first * FRAME - int(RATE * 0.2)):], LIVE_MODEL, self.text())
            elif tail.size > RATE * 3:
                self.done_at = self.audio.size - RATE                # only quiet: drop it, keep the last second
                self.interim = ""
            return self.view()

    def finish(self, keep: set[str] = frozenset()) -> dict:
        with self.lock:
            if self.audio.size - self.done_at > RATE * 0.2:
                self._commit(self.audio.size, keep)
            view = self.view()
        if not view["text"]:
            if self.loudest < 0.001 and self.audio.size > RATE:
                raise SpeechError(BLOCKED)
            if self.audio.size > RATE:
                raise SpeechError("I heard sound but no clear words. Speak a little closer to the microphone.")
        return view

    def view(self) -> dict:
        return dict(id=self.id, phrases=list(self.phrases), interim=self.interim, text=self.text(),
                    seconds=round(self.audio.size / RATE, 1), level=round(self.loudest, 4), changes=self.changes[-20:])


SESSIONS: dict[str, Live] = {}


def start_live() -> Live:
    if not fast_available():
        raise SpeechError("Live dictation needs faster-whisper: pip install faster-whisper")
    now = time.time()
    for key, s in list(SESSIONS.items()):             # forgotten dictations
        if now - s.touched > 120:
            SESSIONS.pop(key, None)
    live = Live()
    SESSIONS[live.id] = live
    return live


def session(live_id: str) -> Live:
    live = SESSIONS.get(live_id)
    if not live:
        raise KeyError(live_id)
    if live.audio.size > RATE * MAX_SESSION_S:
        raise SpeechError("Dictation stops after 10 minutes. Press the mic again to go on.")
    return live


# ---------- a recorded clip (older pages, and browsers without AudioWorklet) ----------
def decode(audio: bytes) -> np.ndarray:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        try:
            from faster_whisper.audio import decode_audio      # PyAV, comes with faster-whisper
            import io
            return decode_audio(io.BytesIO(audio), sampling_rate=RATE)
        except ImportError:
            raise SpeechError("Dictation needs ffmpeg. Install it with: winget install Gyan.FFmpeg")
    run = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
                          "-ac", "1", "-ar", str(RATE), "-f", "f32le", "pipe:1"],
                         input=audio, capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if run.returncode != 0:
        raise SpeechError("The recording could not be read. Try again.")
    return np.frombuffer(run.stdout, dtype=np.float32)


def _fallback():
    global _pipe
    if _pipe is None:
        from transformers import pipeline
        log.info("loading speech model %s", FALLBACK_MODEL)
        _pipe = pipeline("automatic-speech-recognition", model=FALLBACK_MODEL, device="cpu")
    return _pipe


def transcribe(audio: bytes, language: str | None = LANGUAGE) -> str:
    samples = decode(audio)
    seconds = samples.size / RATE
    rms = float(np.sqrt(np.mean(samples ** 2))) if samples.size else 0.0
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    log.info("clip: %d bytes, %.1f s, loudness rms=%.4f peak=%.3f", len(audio), seconds, rms, peak)
    if samples.size < RATE * 0.3:
        return ""
    if peak < 0.001:
        # exact digital silence: the browser gave a blocked or muted microphone, not a quiet room
        raise SpeechError(BLOCKED)
    if rms < 0.0003:
        raise SpeechError("Your voice was too quiet to make out. Speak closer to the microphone, or raise "
                          "the input volume in Windows Settings > System > Sound > Input.")
    if fast_available():
        text = write(samples, FINAL_MODEL)
        from . import spelling
        if text and spelling.available():
            text = spelling.correct(text)[0]
    else:
        with _lock:
            pipe = _fallback()
            kwargs = {"task": "transcribe"}
            if language and language != "auto":
                kwargs["language"] = language
            long_clip = samples.size > RATE * 29
            out = pipe({"raw": louder(samples), "sampling_rate": RATE}, generate_kwargs=kwargs,
                       **({"chunk_length_s": 30, "batch_size": 4} if long_clip else {}))
        text = _clean(str(out.get("text", "")))
    log.info("speech: heard %d words", len(text.split()))
    if not text:
        raise SpeechError("I heard sound but no clear words. Speak a little slower and closer to the microphone.")
    return text


def warm_up() -> None:
    """Load the models in the background at start-up, so the first dictation starts at once."""
    def load():
        try:
            if fast_available():
                with _lock:
                    _whisper(LIVE_MODEL)
                with _lock:
                    _whisper(FINAL_MODEL)
            else:
                with _lock:
                    _fallback()
        except Exception as e:      # dictation then reports the problem when used
            log.warning("speech model not loaded: %s", e)
    threading.Thread(target=load, name="speech-warm-up", daemon=True).start()
