"""Live dictation (pauses, soft voices, silence) and spelling correction."""
import numpy as np
import pytest

from wesla import speech, spelling

RATE = speech.RATE
rng = np.random.default_rng(0)


def voice(seconds, level=0.1):
    """Speech-like sound: a modulated tone over a little noise."""
    t = np.arange(int(RATE * seconds)) / RATE
    return (level * np.sin(2 * np.pi * 220 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))).astype(np.float32)


def quiet(seconds, level=0.0004):
    return rng.normal(0, level, int(RATE * seconds)).astype(np.float32)


def pcm(samples):
    return (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()


@pytest.fixture()
def heard(monkeypatch):
    """Whisper stand-in: names the phrase by its length and model, so the tests need no download."""
    calls = []

    def write(samples, size, context=""):
        calls.append(size)
        return f"[{size} {samples.size / RATE:.0f}s]"
    monkeypatch.setattr(speech, "write", write)
    monkeypatch.setattr(spelling, "available", lambda: False)
    return calls


def feed(live, audio, step=0.5):
    views = []
    n = int(RATE * step)
    for i in range(0, audio.size, n):
        live.add(pcm(audio[i:i + n]))
        views.append(live.update())
    return views


def test_words_appear_while_speaking_and_a_pause_finishes_the_phrase(heard):
    live = speech.Live()
    views = feed(live, np.concatenate([quiet(0.5), voice(3), quiet(1.5), voice(2), quiet(0.3)]))
    assert any(v["interim"].startswith("[base") and not v["phrases"] for v in views)     # live text before the pause
    assert views[-1]["phrases"] == ["[small 3s]"]                                          # the accurate model, after it
    final = live.finish()
    assert final["phrases"] == ["[small 3s]", "[small 2s]"] and final["interim"] == ""
    assert final["text"] == "[small 3s] [small 2s]"


def test_a_soft_voice_still_counts_as_speech(heard):
    live = speech.Live()
    feed(live, np.concatenate([quiet(1), voice(2, level=0.006), quiet(1.2)]))       # about 1/15 of a normal voice
    assert live.view()["phrases"] == ["[small 2s]"]


def test_silence_writes_nothing_and_a_blocked_microphone_says_so(heard):
    live = speech.Live()
    feed(live, quiet(4))
    assert live.view()["phrases"] == [] and heard == []
    blocked = speech.Live()
    feed(blocked, np.zeros(RATE * 2, dtype=np.float32))
    with pytest.raises(speech.SpeechError, match="blocked or muted"):
        blocked.finish()


def test_a_long_phrase_without_pauses_is_cut(heard):
    live = speech.Live()
    feed(live, voice(speech.MAX_PHRASE_S + 3))
    assert len(live.view()["phrases"]) == 1


def test_quiet_audio_is_brought_up():
    loud = speech.louder(np.array([0.01, -0.02, 0.005], dtype=np.float32))
    assert abs(float(np.max(np.abs(loud))) - 0.9) < 1e-3
    assert np.array_equal(speech.louder(np.zeros(3, dtype=np.float32)), np.zeros(3))      # silence stays silence


def test_whisper_fillers_on_quiet_are_dropped():
    assert speech._clean(" Thank you. ") == "" and speech._clean("Thank you for the help") == "Thank you for the help"


# ---------- spelling ----------
needs_spelling = pytest.mark.skipif(not spelling.available(), reason="symspellpy is not installed")


@needs_spelling
@pytest.mark.parametrize("typed, wanted", [
    ("I wnat to know teh latest updats in AI", "I want to know the latest updates in AI"),
    ("can you recieve thier message", "can you receive their message"),
    ("I definately beleive in pyhton", "I definitely believe in python"),
    ("please summerize this documnet", "please summarize this document"),
    ("Teh results are good", "The results are good"),
])
def test_clear_typos_are_fixed(typed, wanted):
    assert spelling.correct(typed)[0] == wanted


@needs_spelling
@pytest.mark.parametrize("text", [
    "Install ollama and run wesla with numpy",     # technical words
    "My friend Ravi lives in Hydrabad",            # names
    "Use iPhone and HTML5 with camelCase",         # mixed case and numbers
    "print(x) ```code``` teh",                     # code
    "what wnat",                                   # too close to call: left alone
])
def test_names_code_and_unsure_words_are_left_alone(text):
    assert spelling.correct(text)[0] == text


@needs_spelling
def test_a_word_the_user_kept_is_not_changed():
    assert spelling.correct("I like wnat", keep={"wnat"})[0] == "I like wnat"
    assert spelling.suggest("recieve") == "receive" and spelling.suggest("receive") is None
