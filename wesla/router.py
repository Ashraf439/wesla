"""Query Router (proposal §4.A).

Order of checks (cheapest first):
 1. Time-sensitive cue in the query            -> WEB   (parametric + LTM may be stale)
 2. Enough confident LTM hits                  -> MEMORY
 3. Parametric draft with low predictive entropy -> PARAMETRIC (reuses the draft)
 4. Otherwise                                  -> WEB
"""
from __future__ import annotations

from .activity import Stopped
import re
from dataclasses import dataclass, field

from .config import MemoryConfig, RouterConfig
from .activity import answer_output, checkpoint
from .llm import Generation, LLMChain
from .storage import MemoryStore
from .types import MemoryItem, Route

# The draft sees the recent conversation, which can hold earlier web passages. A small model then
# often answers "the passage does not mention X" with low entropy: confident, but not an answer.
_ABSTAIN = re.compile(
    r"don'?t know|not sure|"
    # refusals: said confidently (low entropy), so without this they became the answer
    r"\b(?:can[’']?t|cannot|can not|unable to|not able to) (?:answer|help|assist|provide|give|create|generate|fulfil)|"
    r"\b(?:does|do|did)(?: not|n'?t)(?: explicitly| directly)? (?:mention|say|state|specify|provide|contain)\b|"
    r"\b(?:is|are|was|were)(?: not|n'?t)(?: explicitly| directly)? (?:mentioned|stated|specified|provided)\b",
    re.I)

@dataclass
class RouteDecision:
    route: Route
    reason: str
    memory_hits: list[tuple[MemoryItem, float]] = field(default_factory=list)
    draft: Generation | None = None
    draft_messages: list[dict] = field(default_factory=list)   # to continue a draft cut off at its token limit


def conversational_reply(query: str) -> str | None:
    text = query.lower().strip().rstrip(".!?").strip()
    if re.fullmatch(r"(?:(?:hey|hi|hello)[, ]+)?(?:(?:can|could) you )?(?:(?:please|plese) )?(?:tell me )?who is (?:the )?(?:current )?prime ?minister", text):
        return "Which country do you mean?"
    if text in {"hi", "hello", "hey", "hey wesla", "hello wesla", "hi wesla", "good morning", "good evening"}:
        return "Hello! How can I help?"
    if text in {"thanks", "thank you", "thanks wesla", "thank you wesla"}:
        return "You're welcome!"
    if text in {"help", "what can you do", "how can you help me"}:
        return "Ask me a question, attach a file to discuss it, or ask me to research a topic."
    calculation = re.fullmatch(r"(?:(?:what is|what's|calculate)\s+)?(-?\d{1,12})\s*([+*×-])\s*(-?\d{1,12})", text)
    if calculation:
        left, operation, right = calculation.groups()
        a, b = int(left), int(right)
        result = a + b if operation == "+" else a - b if operation == "-" else a * b
        return f"{left} {operation} {right} = {result}"
    return None


class QueryRouter:
    def __init__(self, cfg: RouterConfig, mem_cfg: MemoryConfig, ltm: MemoryStore, llm: LLMChain):
        self.cfg = cfg
        self.mem_cfg = mem_cfg
        self.ltm = ltm
        self.llm = llm
        self._cue = re.compile(r"\b(" + "|".join(re.escape(c) for c in cfg.fresh_cues) + r")\b", re.I)

    def is_time_sensitive(self, query: str) -> bool:
        return bool(self._cue.search(query) or re.search(r"\bwho is (?:the )?(?:prime ?minister|president) of\b", query, re.I))

    def memory_covers(self, query: str) -> bool:
        """Cheap check: would the MEMORY route be taken (no fresh cue, enough LTM hits)?"""
        if self.is_time_sensitive(query):
            return False
        hits = self.ltm.search(query, k=self.mem_cfg.top_k, touch=False)
        good = [s for _, s in hits if s >= self.mem_cfg.hit_threshold]
        return len(good) >= self.cfg.memory_min_hits or bool(good and good[0] >= 0.92)

    def route(self, query: str, column_model: str | None = None, *, history: str = "", require_sources: bool = False) -> RouteDecision:
        hits = self.ltm.search(query, k=self.mem_cfg.top_k, touch=False)
        good = [(it, s) for it, s in hits if s >= self.mem_cfg.hit_threshold]

        if self.is_time_sensitive(query):
            return RouteDecision(Route.WEB, "time-sensitive query", good)

        if len(good) >= self.cfg.memory_min_hits or (good and good[0][1] >= 0.92):
            return RouteDecision(Route.MEMORY, f"{len(good)} LTM hit(s) >= {self.mem_cfg.hit_threshold}", good)

        # An explicitly brief explanation can go straight to generation.
        brief = re.fullmatch(r"explain [\w -]{1,100} in (?:one sentence|simple terms)"
                             r"[.!?]?", query.strip(), re.I)
        if brief and not require_sources and not re.search(r"\b(?:source[s]?|search|cite|news|research|statistics)\b", query, re.I):
            messages = [{"role":"system", "content":"Answer briefly in plain language. Say if you are unsure."}]
            if history:
                messages.append({"role":"user", "content":"Recent conversation:\n" + history})
            messages.append({"role":"user", "content":query})
            checkpoint("Generating a brief explanation")
            with answer_output():
                draft = self.llm.chat(messages, model=column_model, max_tokens=160)
            return RouteDecision(Route.PARAMETRIC, "brief explanation", good, draft, messages)

        if self.cfg.use_entropy and not require_sources:
            prompt = f"Recent conversation:\n{history}\n\nQuestion: {query}" if history else query
            try:
                checkpoint("Testing a direct model answer")
                messages = [{"role": "system", "content": "Answer the question or do the task directly. For requested tables, use a Markdown pipe table with a header and separator row. If you do not know, say 'I don't know'."},
                            {"role": "user", "content": prompt}]
                draft = self.llm.chat(messages, model=column_model, max_tokens=512, want_logprobs=True)
            except Stopped:
                raise
            except Exception as exc:
                import logging
                logging.getLogger("wesla.router").warning("parametric probe failed: %s", exc)
                return RouteDecision(Route.WEB, f"parametric probe failed: {exc!s:.60}", good)
            abstained = bool(_ABSTAIN.search(draft.text))
            if draft.mean_entropy is not None and draft.mean_entropy <= self.cfg.entropy_threshold and not abstained:
                return RouteDecision(Route.PARAMETRIC,
                                     f"entropy {draft.mean_entropy:.2f} <= {self.cfg.entropy_threshold}", good, draft, messages)
            why = "no logprobs from provider" if draft.mean_entropy is None else f"entropy {draft.mean_entropy:.2f}"
            return RouteDecision(Route.WEB, f"uncertain parametric answer ({why})", good, draft)

        return RouteDecision(Route.WEB, "no memory coverage", good)
