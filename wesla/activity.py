"""Per-request progress and cooperative cancellation."""
from contextvars import ContextVar
from contextlib import contextmanager
from typing import Callable
from dataclasses import dataclass, field
from threading import Event

class Stopped(Exception):
    pass

@dataclass
class Activity:
    label: str = "Waiting for the local model"
    emit: Callable[[dict], None] | None = None
    cancelled: Event = field(default_factory=Event)

current = ContextVar("wesla_activity", default=None)

answer_sink = ContextVar("wesla_answer_sink", default=None)

@contextmanager
def answer_output(enabled=True):
    job = current.get()
    token = answer_sink.set(job.emit if job and enabled else None)
    try:
        yield
    finally:
        answer_sink.reset(token)

def checkpoint(label=None):
    job = current.get()
    if job:
        if job.cancelled.is_set():
            raise Stopped("Stopped")
        if label:
            job.label = label
