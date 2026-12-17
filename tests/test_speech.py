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

    class Model:
        def transcribe(self, clip, **kw):
            seen["peak"] = float(np.max(np.abs(clip)))
            seen["prompt"] = kw.get("initial_prompt", "")
            return [type("Segment", (), {"text": " hello wesla ", "no_speech_prob": 0.1})()], None
    monkeypatch.setattr(speech, "fast_available", lambda: True)
    monkeypatch.setattr(speech, "_whisper", lambda size: Model())
    monkeypatch.setattr(speech, "spelling", None, raising=False)
    from wesla import spelling
    monkeypatch.setattr(spelling, "available", lambda: False)
    assert speech.transcribe(b"clip") == "hello wesla"
    assert seen["peak"] == pytest.approx(0.9, abs=0.01)            # brought up to a clear level
    assert "ChatGPT" in seen["prompt"]                              # the vocabulary hint ("AI", not "A1")
