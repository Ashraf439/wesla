"""Spelling correction on this computer, for typed messages and dictation.

SymSpell (symspellpy) with its English word and word-pair frequency lists. It is careful, because a wrong
"correction" is worse than a typo:
- Only words that aren't English words are changed, and only to a word one edit away (two for long words).
- The word before decides between close choices ("I wnat" -> "want", "what wnat" stays), and the best
  choice must be well ahead of the next one; otherwise the word is left alone (the browser still underlines it).
- Names, code, links, numbers, ALL-CAPS and mixed-case words are never changed, nor are the technical words
  below, nor any word the user undid a correction of.
"""
from __future__ import annotations

import math
import re
import threading
from functools import lru_cache

from .log import get_logger

log = get_logger("spelling")

# words people write to WESLA that the dictionary doesn't know (so they aren't "corrected")
TECH = """wesla ollama llama qwen gemma mistral deepseek groq openrouter anthropic claude chatgpt openai gpt llm llms
ai ml nlp rag api apis json yaml toml csv xlsx docx pptx pdf html css js ts jsx tsx sql sqlite mysql postgres postgresql
mongodb redis numpy pandas matplotlib seaborn scipy sklearn pytorch tensorflow keras streamlit gradio fastapi flask django
nodejs npm npx pip venv conda pytest jupyter github gitlab repo repos readme localhost url urls http https
async await const println printf stdin stdout stderr init args kwargs enum bool boolean dict tuple lambda regex
frontend backend fullstack devops kubernetes docker dockerfile webpack vite tailwind bootstrap nextjs vue svelte
typescript javascript kotlin golang rust ruby php dart lua perl haskell scala swift xcode vscode intellij
whatsapp instagram youtube linkedin gmail chatbot chatbots dataset datasets tokenizer tokenizers embeddings
blockchain crypto bitcoin ethereum iot ui ux wifi bluetooth usb hdmi ssd gpu cpu ram os ios android linux ubuntu
""".split()

_WORD = re.compile(r"[A-Za-z][a-z']*")
_lock = threading.Lock()
_sym = None


def _load():
    global _sym
    with _lock:
        if _sym is None:
            import importlib.resources as res
            from symspellpy import SymSpell
            sym = SymSpell(max_dictionary_edit_distance=2, prefix_length=7)
            folder = res.files("symspellpy")
            sym.load_dictionary(str(folder / "frequency_dictionary_en_82_765.txt"), 0, 1)
            sym.load_bigram_dictionary(str(folder / "frequency_bigramdictionary_en_243_342.txt"), 0, 2)
            for word in TECH:
                sym.create_dictionary_entry(word, 50_000_000)
            _sym = sym
            log.info("spelling dictionary loaded: %d words", len(sym.words))
    return _sym


def available() -> bool:
    try:
        import symspellpy  # noqa: F401
        return True
    except ImportError:
        return False


def warm_up() -> None:
    if available():
        threading.Thread(target=_load, name="spelling-warm-up", daemon=True).start()


def _protected(word: str) -> bool:
    return (len(word) < 3 or any(c.isdigit() for c in word) or "_" in word
            or (word[1:] != word[1:].lower())            # ALL CAPS, camelCase, iPhone
            or word.lower() in TECH)


def _missing_letter(typed: str, word: str) -> bool:
    """The typed word is the word with one or more letters left out."""
    if len(word) <= len(typed):
        return False
    it = iter(word)
    return all(c in it for c in typed)


@lru_cache(maxsize=4096)
def suggest(word: str, previous: str = "", sentence_start: bool = False) -> str | None:
    """The correction for one word, or None to leave it as it is."""
    if _protected(word) or (word[0].isupper() and not sentence_start):     # a name
        return None
    sym = _load()
    lower = word.lower()
    if lower in sym.words or lower.rstrip("'s") in sym.words:
        return None
    from symspellpy import Verbosity
    distance = 2 if len(lower) >= 7 else 1
    found = [s for s in sym.lookup(lower, Verbosity.CLOSEST, max_edit_distance=distance) if s.distance > 0]
    if not found:
        return None
    prev = previous.lower()

    def score(s):
        pair = sym.bigrams.get(f"{prev} {s.term}", 0) if prev else 0
        bonus = (1.0 if s.term[0] == lower[0] else 0) + (0.5 if s.term[-1] == lower[-1] else 0)
        if sorted(s.term) == sorted(lower):
            bonus += 1.0                                 # two letters swapped: the commonest typo
        if _missing_letter(lower, s.term):
            bonus += 1.0                                 # a letter left out ("updats", "helo", "progam")
            if re.search(r"(.)\1", s.term) and not re.search(r"(.)\1", lower):
                bonus += 1.0                             # ... usually one of a double letter ("helo" -> "hello")
        return math.log(s.count) + 2.0 * math.log1p(pair) + bonus

    ranked = sorted(found, key=score, reverse=True)
    best = ranked[0]
    if best.count < 100_000:
        return None
    if len(ranked) > 1 and score(best) - score(ranked[1]) < 1.2:
        return None                                      # too close to call: leave it
    out = best.term
    if word[0].isupper():
        out = out[0].upper() + out[1:]
    return out


def correct(text: str, keep: set[str] = frozenset()) -> tuple[str, list[dict]]:
    """Every word of a text, e.g. a dictated sentence: the corrected text and what changed."""
    if not available() or "```" in text or re.search(r"https?://|[{};<>=]{2}", text):
        return text, []
    changes, out, last, prev = [], [], 0, ""
    for m in _WORD.finditer(text):
        word = m.group()
        start = m.start()
        before = text[:start].rstrip()
        sentence_start = not before or before[-1] in ".!?\n"
        fix = None if word.lower() in keep else suggest(word, prev, sentence_start)
        if fix and fix != word:
            out.append(text[last:start] + fix)
            last = m.end()
            changes.append({"from": word, "to": fix, "at": start})
        prev = word
    out.append(text[last:])
    return "".join(out), changes
