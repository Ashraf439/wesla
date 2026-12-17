"""Dictation reports a blocked or too-quiet microphone instead of returning nothing."""
import numpy as np
import pytest

from wesla import speech


def test_blocked_microphone_is_reported(monkeypatch):
    monkeypatch.setattr(speech, "decode", lambda audio: np.zeros(16000 * 3, dtype=np.float32))
    with pytest.raises(speech.SpeechError, match="blocked or muted"):
        speech.transcribe(b"clip")


def test_too_quiet_is_reported(monkeypatch):
    rng = np.random.default_rng(0)
    monkeypatch.setattr(speech, "decode", lambda audio: (rng.standard_normal(16000 * 3) * 0.0002).astype(np.float32) + np.float32(0.002) * (np.arange(16000 * 3) == 5))
    with pytest.raises(speech.SpeechError, match="too quiet"):
        speech.transcribe(b"clip")


def test_quiet_voice_is_amplified_before_whisper(monkeypatch):
    seen = {}
    monkeypatch.setattr(speech, "decode", lambda audio: (np.sin(np.arange(16000 * 2) / 8) * 0.02).astype(np.float32))
    monkeypatch.setattr(speech, "_model", lambda: lambda clip, **kw: seen.setdefault("peak", float(np.max(np.abs(clip["raw"])))) and {"text": " hello wesla "})
    assert speech.transcribe(b"clip") == "hello wesla"
    assert seen["peak"] == pytest.approx(0.5, abs=0.01)
