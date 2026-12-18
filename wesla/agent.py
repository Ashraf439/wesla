"""WESLA orchestrator: wires every component into the proposal's workflow.

Query -> Router -> [Parametric | Memory | Web] -> Extraction & Dedup -> Verification
      -> Dynamic RAG -> Grounded generation -> Learning Judge -> [Discard | Store | Learn-queue]
User feedback -> utility / reliability updates (never direct weight updates).
"""
from __future__ import annotations

import re
import threading
import uuid
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .activity import answer_output, checkpoint
from .adapters import AdapterRegistry
from .answers import AnswerMemory
from .domains import detect, is_personal, persona_for, search_query
from .config import Config
from .dedup import Deduplicator
from .embeddings import Embedder, make_embedder
from .extract import results_to_chunks, select_chunks
from .judge import Candidate, LearningJudge
from .llm import quality_model, LLMChain, make_llm
from .log import get_logger, stage
from .storage import open_memory
from .memory import ShortTermMemory
from .rag import build_messages
from .rewrite import rewrite_followup
from .safety import SafetyResult, check as safety_check
from .router import QueryRouter, conversational_reply
from .search import SearchChain, make_search
from .train_queue import TrainQueue
from .types import Action, Answer, JudgeDecision, MemoryItem, Route, SearchResult, VerifiedChunk, utcnow
from .verify import NLIModel, SourceReputation, Verifier, make_nli


log = get_logger("agent")
# "[1]", "[2] (memory #296, R=0.68)", "[1] (howtogeek.com, verified 0.80)"
_CITATION = re.compile(r"\s*\[\d+\](?:\s*\([^)]*\))?")
# "remember that I am allergic to penicillin" -> a permanent, user-stated memory item
_REMEMBER = re.compile(r"^\s*(?:please\s+)?(?:remember|note down|keep in mind)\s+(?:that\s+)?(.{3,500}?)[.!]?\s*$", re.I)


@dataclass
class _AnswerRecord:
    memory_ids: list[int] = field(default_factory=list)
    domains: list[str] = field(default_factory=list)
    answer_cache_id: int | None = None


class WESLA:
    def __init__(self, cfg: Config, *, embedder: Embedder | None = None, llm: LLMChain | None = None,
                 search: SearchChain | None = None, nli: NLIModel | None = None):
        self.cfg = cfg
        data = Path(cfg.data_dir)
        data.mkdir(parents=True, exist_ok=True)
        with stage(log, "load embedder", backend=cfg.embedding.backend, model=cfg.embedding.model):
            self.embedder = embedder or make_embedder(cfg.embedding.backend, cfg.embedding.model,
                                                      cfg.embedding.dim)
        log.info("embedder: %s (dim %d)", type(self.embedder).__name__, self.embedder.dim)
        self.llm = llm or make_llm(cfg.llm)
        log.info("LLM providers: %s", [p.name for p in self.llm.providers])
        self.search = search or make_search(cfg.search.providers, cfg.search.max_retries, cfg.search.backoff_s)
        log.info("search providers: %s", [p.name for p in self.search.providers])
        with stage(log, "open long-term memory", db=cfg.memory.db_path):
            self.ltm = open_memory(cfg.memory, self.embedder)
        self.stm = ShortTermMemory(self.embedder, cfg.memory.stm_turns, cfg.memory.stm_max_tokens)
        self.reputation = SourceReputation(str(data / "source_reputation.json"))
        v = cfg.verify
        with stage(log, "load NLI model", model=v.nli_model if v.use_nli else "heuristic"):
            nli = nli or make_nli(v.use_nli, v.nli_model)
        self.verifier = Verifier(self.embedder, self.ltm, nli,
                                 self.reputation, v.consensus_sim, v.min_sources,
                                 v.contradiction_threshold, v.recency_half_life_days,
                                 contradiction_min_sim=v.contradiction_min_sim,
                                 memory_k=v.nli_memory_k)
        self.judge = LearningJudge(cfg.judge)
        self.router = QueryRouter(cfg.router, cfg.memory, self.ltm, self.llm)
        self.queue = TrainQueue(cfg.queue.path, cfg.queue.hf_repo)
        self.adapters = AdapterRegistry(str(data / "columns.json"), self.embedder, cfg.llm.ollama_model)
        self.answers = AnswerMemory(str(data / "answers.sqlite"), self.embedder)
        self._domain = cfg.domain          # domain of the question being answered (set per ask)
        self.metrics: Counter = Counter()
        self.llm.pnn_models = self.adapters.pnn_models
        self._answers: dict[str, _AnswerRecord] = {}
        self._learning: threading.Thread | None = None
        self._learn_lock = threading.Lock()

        log.info("WESLA ready: %d LTM items, %d trained column(s)", len(self.ltm), len(self.adapters.columns))

    # ------------------------------------------------------------ helpers
    def _novelty(self, vec: np.ndarray) -> float:
        """1 - similarity to knowledge already learned (or queued for learning)."""
        best = 0.0
        for item, sim in self.ltm.search(vec, k=10, touch=False):
            if item.status in ("learned", "queued"):
                best = max(best, sim)
        return float(1.0 - max(0.0, best))

    def _judge_item(self, item: MemoryItem, vec: np.ndarray | None = None) -> JudgeDecision:
        vec = vec if vec is not None else self.embedder.embed([item.knowledge])[0]
        # novelty must ignore the item itself
        best = 0.0
        for other, sim in self.ltm.search(vec, k=10, touch=False):
            if other.id != item.id and other.status in ("learned", "queued"):
                best = max(best, sim)
        cand = Candidate(text=item.knowledge, reliability=item.reliability, consensus=item.quality,
                         contradiction=0.0, novelty=1.0 - best, recurrences=item.access_count,
                         feedback=item.feedback)  # S from the text, so judge fixes reach stored items
        return self.judge.judge(cand)

    def _apply_decision(self, item: MemoryItem, d: JudgeDecision) -> None:
        item.learning_score = d.score
        item.stability = d.components.get("S", item.stability)
        if d.action == Action.LEARN and item.status == "ltm":
            item.status = "queued"
            self.ltm.update(item)
            self.queue.enqueue(item, d.components, self.embedder.embed([item.knowledge])[0])
            self.metrics["promoted_to_learn"] += 1
        else:
            self.ltm.update(item)

    def _log_candidate(self, vc: VerifiedChunk, vec: np.ndarray, d: JudgeDecision) -> None:
        """Every candidate is logged so the 'train on everything' baseline can be replayed."""
        import json

        rec = {"text": vc.chunk.text, "url": vc.chunk.url, "action": d.action.value,
               "score": round(d.score, 4), "components": {k: round(v, 4) for k, v in d.components.items()},
               "vec": [round(float(x), 5) for x in vec], "at": utcnow().isoformat()}
        with open(Path(self.cfg.data_dir) / "candidates.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def _ingest(self, vc: VerifiedChunk, vec: np.ndarray) -> JudgeDecision | None:
        d = self._ingest_inner(vc, vec)
        if d is not None:
            self._log_candidate(vc, vec, d)
        return d

    def _ingest_inner(self, vc: VerifiedChunk, vec: np.ndarray) -> JudgeDecision | None:
        """Run one verified chunk through the Learning Judge and act on the decision."""
        self.metrics["candidates"] += 1
        if vc.blocked:
            self.metrics["blocked"] += 1
            self.metrics["discard"] += 1
            self.ltm.log("blocked", {"url": vc.chunk.url, "reason": vc.reason})
            return JudgeDecision(0.0, {}, Action.DISCARD, vc.reason)

        # recurrence: same fact already in LTM -> strengthen it instead of duplicating
        hits = self.ltm.search(vec, k=1, touch=False)
        if hits and hits[0][1] >= self.cfg.judge.merge_sim:
            item = hits[0][0]
            item.access_count += 1
            if vc.chunk.url not in item.sources:
                item.sources.append(vc.chunk.url)
            item.reliability = max(item.reliability, vc.authority)
            item.quality = max(item.quality, vc.consensus * (1 - vc.contradiction))
            item.last_access = utcnow()
            d = self._judge_item(item, vec)
            self._apply_decision(item, d)
            self.metrics["recurrence"] += 1
            return d

        cand = Candidate(text=vc.chunk.text, reliability=vc.authority, consensus=vc.consensus,
                         contradiction=vc.contradiction, novelty=self._novelty(vec))
        d = self.judge.judge(cand)
        self.metrics[d.action.value] += 1
        if d.action == Action.DISCARD:
            self.ltm.log("discard", {"url": vc.chunk.url, "score": d.score, "c": d.components})
            return d
        item = MemoryItem(knowledge=vc.chunk.text, sources=[vc.chunk.url], reliability=vc.authority,
                          timestamp=vc.chunk.published or utcnow(), domain=self._domain,
                          quality=d.components["Q"], stability=d.components["S"],
                          learning_score=d.score, status="ltm")
        self.ltm.add(item, vec)
        if d.action == Action.LEARN:
            item.status = "queued"
            self.ltm.update(item)
            self.queue.enqueue(item, d.components, vec)
        return d

    # ------------------------------------------------------------ background learning
    def wait_for_learning(self, timeout: float | None = None) -> None:
        """Block until the previous answer's learning step (NLI + Learning Judge) has finished."""
        t = self._learning
        if t is not None and t.is_alive():
            log.info("waiting for the previous answer's learning step")
            t.join(timeout)

    def _learn_from(self, verified, vecs, checked: set[int]) -> list[JudgeDecision]:
        """Contradiction-check the chunks not used in the answer, then run every candidate through
        the Learning Judge (discard / store in LTM / queue for training)."""
        with self._learn_lock:
            rest = [i for i in range(len(verified)) if i not in checked]
            if rest:
                with stage(log, "verify (rest)", chunks=len(rest)):
                    self.verifier.check_contradictions(verified, vecs, rest)
            decisions = []
            with stage(log, "learning judge", candidates=len(verified)):
                for vc, v in zip(verified, vecs):
                    d = self._ingest(vc, v)
                    if d:
                        decisions.append(d)
                        log.debug("judge %s L_s=%.3f %s %s", d.action.value, d.score,
                                  {k: round(x, 2) for k, x in d.components.items()}, vc.chunk.url)
            log.info("learning: %s", dict(Counter(d.action.value for d in decisions)))
            return decisions

    def _learn_in_background(self, verified, vecs, checked: set[int]) -> None:
        def run():
            try:
                self._learn_from(verified, vecs, checked)
            except Exception:
                log.exception("background learning failed")
        self._learning = threading.Thread(target=run, name="wesla-learn", daemon=True)
        self._learning.start()

    # ------------------------------------------------------------ main entry
    def ask(self, query: str, *, model_override: str | None = None, conversation=None, research_query: str | None = None) -> Answer:
        self.wait_for_learning()
        qid = uuid.uuid4().hex[:6]
        log.info("=== query %s: %r", qid, query[:200])
        try:
            with stage(log, f"query {qid} total"):
                ans = self._ask(query, model_override, conversation, research_query)
        except Exception:
            self.metrics["errors"] += 1
            raise
        log.info("=== query %s answered via %s; judge=%s; sources=%d", qid, ans.route.value,
                 ans.debug.get("decision_counts"), len(ans.sources))
        return ans

    def _fixed_reply(self, query: str, conversation, text: str, reason: str, generator: str,
                     route: Route = Route.PARAMETRIC, sources: list[str] | None = None,
                     rec: "_AnswerRecord | None" = None, **extra) -> Answer:
        """A reply that needs no search or generation: safety, remembered facts, answer memory."""
        stm = conversation if conversation is not None else self.stm
        stm.add("user", query)
        stm.add("assistant", text)
        key = uuid.uuid4().hex[:10]
        self._answers[key] = rec or _AnswerRecord()
        self.metrics[f"route_{route.value}"] += 1
        return Answer(text=text, route=route, contexts=[], sources=sources or [], decisions=[],
                      debug={"answer_id": key, "generator": generator, "route_reason": reason, **extra})

    @staticmethod
    def _finish(text: str, dom, safety: SafetyResult) -> str:
        """Safety banner above, precautions and the domain's professional-advice line below."""
        if safety.banner and dom.name == "healthcare" and safety.banner not in text:
            text = f"{safety.banner}\n\n{text}"
        if safety.caution and safety.caution not in text:
            text = f"{text}\n\n{safety.caution}"
        if dom.disclaimer and dom.disclaimer not in text:
            text = f"{text}\n\n{dom.disclaimer}"
        return text

    def _ask(self, query: str, model_override=None, conversation=None, research_query: str | None = None) -> Answer:
        self.metrics["queries"] += 1
        safety = safety_check(research_query or query)
        if safety.action != "allow":
            self.metrics[f"safety_{safety.action}"] += 1
            log.info("safety: %s (%s)", safety.action, safety.category)
            return self._fixed_reply(query, conversation, safety.message, f"safety rule: {safety.category}",
                                     "Safety rules", safety=safety.category)
        if not research_query and (fact := _REMEMBER.match(query)):
            fact_text = fact[1].strip()
            item = MemoryItem(knowledge=fact_text, sources=["user-stated"], reliability=0.9, timestamp=utcnow(),
                              domain=detect(fact_text).name, quality=0.6, stability=0.7, feedback=0.3,
                              access_count=1, status="ltm")
            self.ltm.add(item)
            self.metrics["user_facts"] += 1
            return self._fixed_reply(query, conversation,
                                     f"Got it. I've saved this to my permanent memory: \"{fact_text}\". "
                                     "You can remove it any time from the Memory panel.",
                                     "user asked to remember", "Permanent memory", route=Route.MEMORY,
                                     rec=_AnswerRecord(memory_ids=[item.id]))
        if not research_query and (text := conversational_reply(query)):
            stm = conversation if conversation is not None else self.stm
            stm.add("user", query)
            stm.add("assistant", text)
            key = uuid.uuid4().hex[:10]
            self._answers[key] = _AnswerRecord()
            self.metrics["route_parametric"] += 1
            return Answer(text=text, route=Route.PARAMETRIC, contexts=[], sources=[], decisions=[],
                          debug={"answer_id":key, "generator":"built-in", "route_reason":"conversational shortcut"})
        with stage(log, "select column"):
            model, model_reason = self.adapters.model_for(query)
        if model_override:
            model, model_reason = model_override, model_override
        log.info("model: %s", model_reason)
        stm = conversation if conversation is not None else self.stm
        original = query
        previous = [t.text for t in stm.turns if t.role == "user"]
        with stage(log, "rewrite follow-up"):
            normalized = re.sub(r"\bprimeminister\b", "prime minister", research_query or query, flags=re.I)
            normalized = re.sub(r"\binida\b", "India", normalized, flags=re.I)
            normalized = re.sub(r"\bpresident of (?:the )?(?:america|usa|us|u\.s\.a?\.?)(?=[\s?.!]|$)",
                                "president of the United States", normalized, flags=re.I)
            explicit_office = re.search(r"\bwho is (?:the )?(?:current )?(?:prime minister|president) of (?!that |this )", normalized, re.I)
            query = normalized if research_query or explicit_office else rewrite_followup(self.llm, normalized, previous)
        dom = detect(query)
        if dom.name == "general" and previous and len(original.split()) <= 8:
            dom = detect(previous[-1])        # a short follow-up keeps the conversation's domain
        self._domain = dom.name
        if (not model_override and dom.name in self.cfg.llm.quality_domains and model == self.cfg.llm.ollama_model
                and any(p.name == "ollama" for p in self.llm.providers) and (better := quality_model(self.cfg.llm))):
            model, model_reason = better, f"{better} for {dom.name} answers (accuracy over speed)"
            log.info("model: %s", model_reason)
        personal = is_personal(dom, original)
        log.info("domain: %s%s", dom.name, " (personal)" if personal else "")
        if not research_query and (hit := self.answers.lookup(query, dom.answer_ttl_days)):
            entry, sim = hit
            self.answers.touch(entry.id)           # asked again: the answer is now permanent
            self.metrics["answer_memory_hits"] += 1
            when = entry.created_at.strftime("%d %b %Y %H:%M UTC")
            log.info("answer memory hit #%d (similarity %.2f)", entry.id, sim)
            return self._fixed_reply(original, conversation, entry.answer,
                                     f"answered before on {when}; reused from answer memory (similarity {sim:.2f})",
                                     "Answer memory", route=Route.MEMORY, sources=entry.sources,
                                     rec=_AnswerRecord(answer_cache_id=entry.id), domain=dom.name,
                                     answer_memory={"id": entry.id, "permanent": True, "asked_before": entry.hits + 1})
        history = stm.render(query)
        with stage(log, "route"):
            rd = self.router.route(query, column_model=model, history=history,
                                   require_sources=bool(research_query) or dom.needs_sources)
        log.info("route=%s (%s); memory hits=%d", rd.route.value, rd.reason, len(rd.memory_hits))
        self.metrics[f"route_{rd.route.value}"] += 1
        debug: dict = {"route_reason": rd.reason, "model": model_reason, "domain": dom.name}
        if query != original:
            debug["rewritten_query"] = query
        rec = _AnswerRecord()
        decisions: list[JudgeDecision] = []
        pending_learn = None

        if rd.route == Route.PARAMETRIC and rd.draft is not None:
            debug["generator"] = f"{rd.draft.provider}:{rd.draft.model}"
            draft = rd.draft
            if draft.truncated and rd.draft_messages and hasattr(self.llm, "finish"):
                checkpoint("Finishing the answer")
                with stage(log, "finish answer"):
                    draft = self.llm.finish(rd.draft_messages, draft, model=model, max_tokens=self.cfg.llm.max_tokens,
                                            temperature=self.cfg.llm.temperature)
            text, contexts, sources = draft.text, [], []
        else:
            ctx: list[tuple[str, str]] = []
            sources: list[str] = []
            if rd.route == Route.MEMORY:
                checkpoint("Retrieving long-term memory")
                hits = self.ltm.search(query, k=self.cfg.memory.top_k, touch=True)
                hits = [(it, s) for it, s in hits if s >= self.cfg.memory.hit_threshold * 0.9]
                for it, _ in hits:
                    ctx.append((it.knowledge, f"memory #{it.id}, R={it.reliability:.2f}"))
                    sources.extend(it.sources[:1])
                    rec.memory_ids.append(it.id)
                    # retrieval raises C_i -> re-judge; frequently used facts get promoted to Learn
                    decisions.append(self._judge_item(it))
                    self._apply_decision(it, decisions[-1])
            else:
                self.metrics["web_searches"] += 1
                with stage(log, "web search", providers=[p.name for p in self.search.providers]):
                    web_query = search_query(dom, query)
                    if web_query != query:
                        debug["search_query"] = web_query
                    results = self.search.search(web_query, self.cfg.search.max_results)
                if re.search(r"\bwho is (?:the )?(?:current )?prime minister of india[?.! ]*$", query, re.I):
                    profile = "https://www.pmindia.gov.in/en/pms-profile/"
                    results = [SearchResult("Prime Minister’s Office", profile, "")] + [r for r in results if r.url != profile]
                debug["search_errors"] = getattr(self.search, "last_errors", [])
                for e in debug["search_errors"]:
                    log.warning("search error: %s", e)
                log.info("search returned %d result(s)", len(results))
                if not results:
                    log.warning("no web results - answering without web context")
                c = self.cfg.chunk
                with stage(log, "fetch + chunk pages", n=len(results), fetch=self.cfg.search.fetch_pages):
                    chunks = results_to_chunks(results, self.cfg.search.fetch_pages, c.min_tokens,
                                               c.max_tokens, c.overlap_tokens,
                                               self.cfg.search.fetch_budget_s, self.cfg.search.fetch_timeout_s)
                log.info("%d chunk(s) from %d page(s)", len(chunks), len(results))
                # dedup is per batch: re-observing a known fact in a later query must
                # reach the LTM merge step, because recurrence is the utility signal U
                dedup = Deduplicator(self.cfg.dedup.threshold, self.cfg.dedup.num_perm,
                                     self.cfg.dedup.shingle_size)
                chunks, dropped = dedup.filter(chunks)
                n_before = len(chunks)
                chunks = select_chunks(chunks, query, c.max_chunks, c.max_chunks_per_page)
                if len(chunks) < n_before:
                    log.info("kept the %d most relevant of %d chunks", len(chunks), n_before)
                self.metrics["dedup_dropped"] += dropped
                log.info("dedup kept %d, dropped %d", len(chunks), dropped)
                # cheap signals for every chunk; the slow NLI contradiction check only for the
                # chunks that will actually be shown to the model, the rest after answering
                with stage(log, "verify", chunks=len(chunks)):
                    verified, vecs = self.verifier.verify(chunks, run_nli=False)
                qv = self.embedder.embed([query])[0]
                order = sorted(range(len(verified)),
                               key=lambda i: -(0.6 * float(vecs[i] @ qv) + 0.4 * verified[i].score))
                order = [i for i in order if verified[i].score >= self.cfg.verify.min_verified_score]
                top_k = self.cfg.memory.top_k
                checked: set[int] = set()
                picked: list[int] = []
                with stage(log, "contradiction check (answer chunks)"):
                    while len(picked) < top_k and len(checked) < len(order):
                        batch = [i for i in order if i not in checked][: top_k - len(picked) + 1]
                        self.verifier.check_contradictions(verified, vecs, batch)
                        checked.update(batch)
                        picked += [i for i in batch if not verified[i].blocked]
                picked = sorted(picked, key=order.index)[:top_k]
                log.info("verified: %d of %d checked chunk(s) blocked; %d used",
                         sum(verified[i].blocked for i in checked), len(checked), len(picked))
                for i in picked:
                    vc = verified[i]
                    ctx.append((vc.chunk.text, f"{vc.chunk.domain}, verified {vc.score:.2f}"))
                    sources.append(vc.chunk.url)
                    rec.domains.append(vc.chunk.domain)
                # include any decent memory hits too
                for it, s in rd.memory_hits[:2]:
                    ctx.append((it.knowledge, f"memory #{it.id}"))
                    rec.memory_ids.append(it.id)
                # every verified candidate goes through the Learning Judge
                if self.cfg.learn.background:
                    pending_learn = (verified, vecs, checked)   # started after generation
                    debug["learning"] = "running in the background after this answer"
                else:
                    decisions += self._learn_from(verified, vecs, checked)
                debug["verification"] = [
                    {"url": vc.chunk.url, "auth": round(vc.authority, 2), "cons": round(vc.consensus, 2),
                     "rec": round(vc.recency, 2), "contra": round(vc.contradiction, 2),
                     "support": vc.supporting_domains, "blocked": vc.blocked} for vc in verified]
            from .skills import answer_guide
            guide, used_skills = answer_guide(query)
            from .codegen import command_rules, wants_commands
            commands = command_rules() if wants_commands(original) or wants_commands(query) else ""
            msgs = build_messages(query, ctx, history, persona="\n\n".join(x for x in (persona_for(dom, query), guide, commands) if x).strip())
            if used_skills:
                log.info("skills: %s", ", ".join(used_skills))
                debug["skills"] = used_skills
            token_limit = self.cfg.llm.max_tokens
            if re.fullmatch(r".*?who is (?:the )?(?:current )?(?:prime ?minister|president) of [\w -]+[?.!]?", query, re.I):
                msgs[0] = {**msgs[0], "content":msgs[0]["content"] + " Give the name in one sentence with a source citation. Say if the evidence is insufficient."}
                token_limit = min(token_limit, 96)
            # For a direct identity question, use the name from the official profile
            # when its introductory sentence is present in the retrieved evidence.
            office_name = None
            profile_url = "https://www.pmindia.gov.in/en/pms-profile/"
            if sources and profile_url in sources and re.search(r"\bwho is (?:the )?(?:current )?prime minister of india[?.! ]*$", query, re.I):
                for vc in verified:
                    if vc.blocked or vc.chunk.url != profile_url:
                        continue
                    match = re.search(r"\b(?:Shri|Smt\.?) ([A-Z][\w.-]+(?: [A-Z][\w.-]+){1,4}) was sworn[- ]in as India[’']s Prime Minister", vc.chunk.text)
                    if match:
                        office_name = match[1]
                        break
            if office_name:
                text = f"The Prime Minister of India is {office_name}. [1]"
                sources, contexts = [profile_url], [vc.chunk.text]
                debug["generator"] = "Official profile lookup"
            elif rd.route == Route.WEB and not sources and (research_query or self.router.is_time_sensitive(query)):
                text = "I couldn’t verify the current answer from a reliable source."
                contexts = []
                debug["no_sources"] = True
            else:
                with stage(log, "generate answer", model=model, contexts=len(ctx)), answer_output(not (research_query and not sources)):
                    gen = self.llm.chat(msgs, model=model, max_tokens=token_limit,
                                        temperature=self.cfg.llm.temperature)
                    if gen.truncated and token_limit >= self.cfg.llm.max_tokens and hasattr(self.llm, "finish"):
                        gen = self.llm.finish(msgs, gen, model=model, max_tokens=token_limit,
                                              temperature=self.cfg.llm.temperature)
                for e in self.llm.last_errors:
                    log.warning("LLM provider error (fell back): %s", e)
                log.info("generated %d chars with %s:%s", len(gen.text), gen.provider, gen.model)
                text, contexts = gen.text, [c for c, _ in ctx]
                if not ctx:
                    # nothing to cite, yet small models still write "[1] (memory #296, R=0.68)"
                    text = _CITATION.sub("", text).strip()
                    text = f"{text}\n\n_No sources were found for this question; this answer is from the model's own knowledge._"
                    debug["no_sources"] = True
                debug["generator"] = f"{gen.provider}:{gen.model}"

        text = self._finish(text, dom, safety)
        sources = list(dict.fromkeys(sources))
        if sources and not debug.get("no_sources") and rd.route != Route.PARAMETRIC:
            rec.answer_cache_id = self.answers.add(query, text, sources, rd.route.value, dom.name,
                                                   volatile=self.router.is_time_sensitive(query) or dom.name == "finance")
            debug["answer_memory"] = {"id": rec.answer_cache_id, "permanent": False}
        if pending_learn is not None:
            self._learn_in_background(*pending_learn)
            checkpoint("Background learning dispatched")
        stm.add("user", original)
        stm.add("assistant", text)
        answer_id = uuid.uuid4().hex[:10]
        self._answers[answer_id] = rec
        debug["answer_id"] = answer_id
        debug["decision_counts"] = dict(Counter(d.action.value for d in decisions))
        return Answer(text=text, route=rd.route, contexts=contexts, sources=list(dict.fromkeys(sources)),
                      decisions=decisions, debug=debug)

    # ------------------------------------------------------------ feedback (§4.I)
    def feedback(self, answer_id: str, rating: int, correction: str = "") -> dict:
        """rating: +1 helpful / -1 wrong. Feedback only changes memory scores and
        source reputation; it never touches model weights directly."""
        self.wait_for_learning()
        rec = self._answers.get(answer_id)
        if rec is None:
            raise KeyError(f"unknown answer id {answer_id}")
        rating = 1 if rating > 0 else -1
        changed = []
        if rec.answer_cache_id is not None:
            # helpful -> keep this answer permanently; wrong -> forget it so the next ask searches again
            self.answers.feedback(rec.answer_cache_id, rating)
        for mid in rec.memory_ids:
            item = self.ltm.get(mid)
            if not item:
                continue
            item.feedback = 0.7 * item.feedback + 0.3 * rating
            item.reliability = float(np.clip(item.reliability + 0.05 * rating, 0.05, 0.98))
            if rating < 0 and item.status == "queued":
                item.status = "ltm"
                self.queue.retract(item.id, "negative user feedback")
                self.metrics["retracted"] += 1
            d = self._judge_item(item)
            self._apply_decision(item, d)
            changed.append(mid)
        for dom in set(rec.domains):
            self.reputation.adjust(dom, 0.02 * rating)
        if correction.strip():
            item = MemoryItem(knowledge=correction.strip(), sources=["user-correction"], reliability=0.65,
                              timestamp=utcnow(), domain=detect(correction).name, quality=0.5, stability=0.6,
                              feedback=0.3, access_count=1)
            self.ltm.add(item)
            changed.append(item.id)
        self.ltm.log("feedback", {"answer_id": answer_id, "rating": rating, "items": changed})
        self.metrics["feedback"] += 1
        return {"updated_memory_ids": changed}

    def sync_training_results(self, run_dir: str) -> dict:
        """Apply a trainer run directory: copy its columns.json and apply trained.json
        (accepted ids -> 'learned'; rejected, i.e. rolled back -> 'ltm' so RAG still serves them)."""
        import json
        import shutil

        self.wait_for_learning()
        run = Path(run_dir)
        if (run / "columns.json").exists():
            registry = json.loads((run / "columns.json").read_text())
            for col in registry.get("columns", []):
                if col.get("architecture") == "pnn":
                    if not re.fullmatch(r"col_[0-9]+", col["id"]):
                        raise ValueError("Invalid PNN column id")
                    relative = Path("columns") / col["id"] / f"v{int(col['version'])}"
                    target = Path(self.cfg.data_dir) / relative
                    target.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(run / relative / "pnn.pt", target / "pnn.tmp")
                    (target / "pnn.tmp").replace(target / "pnn.pt")
            dest = Path(self.cfg.data_dir) / "columns.json"
            dest.with_suffix(".tmp").write_text(json.dumps(registry))
            dest.with_suffix(".tmp").replace(dest)
        res = json.loads((run / "trained.json").read_text())
        n_ok = n_back = 0
        for mid in res.get("accepted", []):
            item = self.ltm.get(int(mid))
            if item:
                item.status = "learned"
                self.ltm.update(item)
                n_ok += 1
        for mid in res.get("rejected", []):
            item = self.ltm.get(int(mid))
            if item and item.status == "queued":
                item.status = "ltm"
                self.ltm.update(item)
                n_back += 1
        self.adapters.reload()
        self.ltm.log("sync", {"accepted": n_ok, "rejected": n_back})
        return {"learned": n_ok, "returned_to_ltm": n_back, "columns": len(self.adapters.columns)}

    def recheck_queue(self, dry_run: bool = False) -> list[dict]:
        """Re-judge every pending queue item with the current Learning Judge.

        A queue record is judged once, when it is added; later judge fixes never reach it.
        Items that would no longer be LEARNed are retracted and go back to plain LTM (RAG only)."""
        self.wait_for_learning()
        out = []
        for rec in self.queue.pending():
            mid = rec["memory_id"]
            item = self.ltm.get(mid)
            if item is None:
                out.append({"id": mid, "action": "retract", "reason": "memory item no longer exists"})
                if not dry_run:
                    self.queue.retract(mid, "re-judged: memory item no longer exists")
                continue
            d = self._judge_item(item)
            keep = d.action == Action.LEARN
            out.append({"id": mid, "action": "keep" if keep else "retract", "reason": d.rationale,
                        "S": round(d.components["S"], 2), "text": item.knowledge[:70]})
            if dry_run or keep:
                continue
            item.status = "ltm"
            item.learning_score = d.score
            item.stability = d.components["S"]
            self.ltm.update(item)
            self.queue.retract(mid, f"re-judged: {d.rationale}")
            self.metrics["retracted"] += 1
        self.ltm.log("recheck_queue", {"dry_run": dry_run,
                                       "retracted": [r["id"] for r in out if r["action"] == "retract"]})
        return out

    def stats(self) -> dict:
        self.wait_for_learning()
        m = dict(self.metrics)
        cands = m.get("candidates", 0)
        if cands:
            m["pct_learn"] = round(100 * (m.get("learn", 0) + m.get("promoted_to_learn", 0)) / cands, 1)
            m["pct_store"] = round(100 * m.get("store", 0) / cands, 1)
            m["pct_discard"] = round(100 * m.get("discard", 0) / cands, 1)
        m["memory"] = self.ltm.stats()
        m["answer_memory"] = self.answers.stats()
        m["queue_pending"] = len(self.queue.pending())
        return m

