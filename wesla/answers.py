"""Answer memory: questions WESLA has already answered, so a repeat is answered at once.

Two tiers, as the memory design asks:
  temporary  - every sourced answer is kept for its domain's time-to-live (finance 1 day,
               healthcare 14 days, others 30 days; anything time-sensitive 1 day).
  permanent  - an answer becomes permanent when it proves important: the question is asked
               again, or the user rates the answer helpful. Time-sensitive answers still expire
               after a day, because "latest" facts change.
A helpful rating promotes the entry; an unhelpful rating deletes it, so the next ask searches again.
"""
from __future__ import annotations

import json
import re
import sqlite3
import string
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from .embeddings import Embedder

_SCHEMA = """
CREATE TABLE IF NOT EXISTS answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question TEXT NOT NULL,
    normalized TEXT NOT NULL,
    answer TEXT NOT NULL,
    sources TEXT NOT NULL,
    route TEXT NOT NULL,
    domain TEXT NOT NULL,
    volatile INTEGER NOT NULL DEFAULT 0,
    permanent INTEGER NOT NULL DEFAULT 0,
    hits INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_used TEXT NOT NULL,
    vec BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_answers_norm ON answers(normalized);
"""


def normalize(text: str) -> str:
    text = text.lower().replace("’", "'")
    text = "".join(" " if ch in string.punctuation and ch != "'" else ch for ch in text)
    text = re.sub(r"\b(?:hey|hi|hello|wesla|please|plz|pls|can you|could you|tell me)\b", " ", text)
    return " ".join(text.split())


_STOP = set("""a an the is are was were be been of in on at to for by with and or who whom what which when where
why how do does did can could would should i me my you your it its this that these those there any some""".split())


def _content(norm: str) -> set[str]:
    return {w for w in norm.split() if w not in _STOP}


def same_question(a: str, b: str) -> bool:
    """Guards on top of embedding similarity: '2024' vs '2023' or 'France' vs 'Germany' are
    different questions even when their embeddings are close."""
    if re.findall(r"\d+", a) != re.findall(r"\d+", b):
        return False
    ca, cb = _content(a), _content(b)
    if not ca or not cb:
        return a == b
    return len(ca & cb) / len(ca | cb) >= 0.6


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class StoredAnswer:
    id: int
    question: str
    answer: str
    sources: list[str]
    route: str
    domain: str
    volatile: bool
    permanent: bool
    hits: int
    created_at: datetime


class AnswerMemory:
    def __init__(self, path: str, embedder: Embedder, similarity: float = 0.93,
                 permanent_ttl_days: float = 365.0):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(_SCHEMA)
        self.embedder = embedder
        self.similarity = similarity
        self.permanent_ttl = permanent_ttl_days

    def _entry(self, r: sqlite3.Row) -> StoredAnswer:
        return StoredAnswer(r["id"], r["question"], r["answer"], json.loads(r["sources"]), r["route"],
                            r["domain"], bool(r["volatile"]), bool(r["permanent"]), r["hits"],
                            datetime.fromisoformat(r["created_at"]))

    def _expired(self, r: sqlite3.Row, ttl_days: float, now: datetime) -> bool:
        if r["volatile"]:
            ttl_days = min(ttl_days, 1.0)
        elif r["permanent"]:
            ttl_days = max(ttl_days, self.permanent_ttl)
        return now - datetime.fromisoformat(r["created_at"]) > timedelta(days=ttl_days)

    def lookup(self, question: str, ttl_days: float = 30.0) -> tuple[StoredAnswer, float] | None:
        """The stored answer to this question (or a near-identical wording) that is still fresh."""
        now, norm = _now(), normalize(question)
        if not norm:
            return None
        rows = self.db.execute("SELECT * FROM answers").fetchall()
        if not rows:
            return None
        qv = self.embedder.embed([norm])[0]
        best, best_sim = None, 0.0
        for r in rows:
            if r["normalized"] == norm:
                sim = 1.0
            elif same_question(norm, r["normalized"]):
                sim = float(np.frombuffer(r["vec"], dtype=np.float32) @ qv)
            else:
                continue
            if sim > best_sim and not self._expired(r, ttl_days, now):
                best, best_sim = r, sim
        if best is None or best_sim < self.similarity:
            return None
        return self._entry(best), best_sim

    def add(self, question: str, answer: str, sources: list[str], route: str, domain: str,
            volatile: bool) -> int:
        norm = normalize(question)
        vec = self.embedder.embed([norm])[0].astype(np.float32)
        now = _now().isoformat()
        # one entry per wording: a fresh answer replaces an expired or older one
        self.db.execute("DELETE FROM answers WHERE normalized=?", (norm,))
        cur = self.db.execute(
            "INSERT INTO answers(question, normalized, answer, sources, route, domain, volatile, permanent, hits,"
            " created_at, last_used, vec) VALUES (?,?,?,?,?,?,?,0,0,?,?,?)",
            (question, norm, answer, json.dumps(sources), route, domain, int(volatile), now, now, vec.tobytes()))
        self.db.commit()
        return int(cur.lastrowid)

    def touch(self, answer_id: int) -> None:
        """Asked again: count it and make it permanent (it has proved worth keeping)."""
        self.db.execute("UPDATE answers SET hits=hits+1, permanent=1, last_used=? WHERE id=?",
                        (_now().isoformat(), answer_id))
        self.db.commit()

    def feedback(self, answer_id: int, rating: int) -> None:
        if rating > 0:
            self.db.execute("UPDATE answers SET permanent=1 WHERE id=?", (answer_id,))
        else:
            self.db.execute("DELETE FROM answers WHERE id=?", (answer_id,))
        self.db.commit()

    def forget(self, answer_id: int) -> None:
        self.db.execute("DELETE FROM answers WHERE id=?", (answer_id,))
        self.db.commit()

    def stats(self) -> dict:
        r = self.db.execute("SELECT COUNT(*) total, COALESCE(SUM(permanent),0) permanent FROM answers").fetchone()
        return {"total": r["total"], "permanent": r["permanent"], "temporary": r["total"] - r["permanent"]}
