"""On-demand web search (proposal §4.B).

Providers are tried in order with exponential backoff. `ddgs` needs no key;
Tavily needs TAVILY_API_KEY and is best kept for verification queries.
`StaticSearch` returns canned results (tests / offline demos).
"""
from __future__ import annotations

import os
import re
import time
from datetime import datetime
from typing import Protocol

from .log import get_logger
from .types import SearchResult

log = get_logger("search")


class SearchProvider(Protocol):
    name: str

    def search(self, query: str, max_results: int) -> list[SearchResult]: ...


def _parse_date(s) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None


class DDGSSearch:
    name = "ddgs"
    BACKENDS = ("auto", "bing", "google", "yahoo", "brave", "duckduckgo")

    def search(self, query: str, max_results: int) -> list[SearchResult]:
        try:
            from ddgs import DDGS  # current package name
        except ImportError:
            try:  # older name
                from duckduckgo_search import DDGS  # type: ignore
            except ImportError:
                raise RuntimeError("ddgs is not installed - run: pip install ddgs") from None
        def usable(rows):
            results = []
            for row in rows:
                url = row.get("href") or row.get("url") or ""
                if url.startswith(("https://", "http://")):
                    results.append(SearchResult(title=row.get("title", ""), url=url, snippet=row.get("body", "")))
            return results

        # "auto" can pick an engine that returns only relative redirect paths ("/go/v1/..."),
        # which cannot be fetched or cited, and single engines (DuckDuckGo itself included)
        # get rate-limited or blocked. Try engines in turn and keep the first usable answer.
        errors: list[str] = []
        with DDGS() as d:
            for backend in self.BACKENDS:
                try:
                    results = usable(d.text(query, max_results=max_results, backend=backend))
                except Exception as exc:
                    errors.append(f"{backend}: {exc!s:.60}")
                    continue
                if results:
                    if backend != "auto":
                        log.info("ddgs: using %s backend (%s)", backend, "; ".join(errors) or "auto unusable")
                    return results
                errors.append(f"{backend}: no usable links")
        raise RuntimeError("no backend returned usable results - " + "; ".join(errors))


class TavilySearch:
    name = "tavily"

    def __init__(self, api_key: str | None = None):
        self.api_key = api_key or os.environ.get("TAVILY_API_KEY", "")

    def search(self, query: str, max_results: int) -> list[SearchResult]:
        if not self.api_key:
            raise RuntimeError("TAVILY_API_KEY not set")
        import requests

        r = requests.post("https://api.tavily.com/search", timeout=30, json={
            "api_key": self.api_key, "query": query, "max_results": max_results,
            "include_raw_content": True,
        })
        r.raise_for_status()
        return [SearchResult(title=x.get("title", ""), url=x["url"], snippet=x.get("content", ""),
                             content=x.get("raw_content") or "",
                             published=_parse_date(x.get("published_date")))
                for x in r.json().get("results", [])]


class StaticSearch:
    """Returns fixed results for any query. Used by tests and the offline demo."""
    name = "static"

    def __init__(self, results: list[SearchResult] | dict[str, list[SearchResult]]):
        self.results = results

    def search(self, query: str, max_results: int) -> list[SearchResult]:
        if isinstance(self.results, dict):
            for key, res in self.results.items():
                if key.lower() in query.lower():
                    return res[:max_results]
            return []
        return self.results[:max_results]


class SearchChain:
    def __init__(self, providers: list[SearchProvider], max_retries: int = 3, backoff_s: float = 2.0):
        self.providers = providers
        self.max_retries = max_retries
        self.backoff_s = backoff_s
        self.last_errors: list[str] = []

    def search(self, query: str, max_results: int = 6) -> list[SearchResult]:
        self.last_errors = []
        res = self._run(query, max_results, self.max_retries)
        if not res:
            # Engines often return nothing for conversational phrasings ("who is the ... of the
            # america") yet answer the bare keywords; give the query one keyword-only retry.
            short = keyword_query(query)
            if short and short.lower() != query.lower().strip():
                log.info("search: retrying with keyword query %r", short)
                res = self._run(short, max_results, 1)
        return res

    def _run(self, query: str, max_results: int, max_retries: int) -> list[SearchResult]:
        for p in self.providers:
            for attempt in range(max_retries):
                try:
                    t0 = time.perf_counter()
                    res = p.search(query, max_results)
                    log.info("search %s attempt %d: %d result(s) in %.2fs", p.name, attempt + 1, len(res),
                             time.perf_counter() - t0)
                    if res:
                        return res
                    break  # empty result: try next provider
                except Exception as exc:
                    wait = self.backoff_s * (2 ** attempt)
                    log.warning("search %s attempt %d failed: %s (retrying in %.0fs)", p.name, attempt + 1,
                                exc, wait if attempt + 1 < self.max_retries else 0)
                    self.last_errors.append(f"{p.name}#{attempt + 1}: {exc!s:.120}")
                    if attempt + 1 < max_retries:
                        time.sleep(wait)
        return []


_QUERY_STOP = set("""a an the is are was were be of in on at to for by with and or who whom what which
when where why how do does did can could would should please tell me about current currently now""".split())


def keyword_query(query: str) -> str:
    """'who is the president of the america?' -> 'president america'."""
    words = re.findall(r"[\w.+#-]+", query)
    return " ".join(w for w in words if w.lower() not in _QUERY_STOP)


def make_search(names: list[str], max_retries: int = 3, backoff_s: float = 2.0) -> SearchChain:
    registry = {"ddgs": DDGSSearch, "tavily": TavilySearch}
    providers = [registry[n]() for n in names if n in registry]
    return SearchChain(providers, max_retries, backoff_s)
