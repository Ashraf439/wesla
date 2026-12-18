"""LLM providers behind one interface, with automatic fallback.

OllamaLLM   - the *learning* model (Llama 3.2 1B/3B + LoRA columns), local.
              Requests token logprobs so the router can compute predictive entropy.
OpenAICompatLLM - Groq / OpenRouter free tiers, used as a fallback generator or helper.
EchoLLM     - deterministic stub for tests and offline demos.
"""
from __future__ import annotations

import json
from .activity import answer_sink, checkpoint, current, Stopped
import math
import os
from dataclasses import dataclass, replace
from typing import Protocol

import requests

from .log import get_logger

log = get_logger("llm")


@dataclass
class Generation:
    text: str
    provider: str
    model: str
    mean_entropy: float | None = None  # nats/token over top-k logprobs, if available
    truncated: bool = False             # stopped at max_tokens, mid-answer


class LLM(Protocol):
    name: str

    def chat(self, messages: list[dict], model: str | None = None, max_tokens: int = 512,
             temperature: float = 0.2, want_logprobs: bool = False) -> Generation: ...


def _entropy_from_top_logprobs(tokens: list[dict]) -> float | None:
    """tokens: [{"top_logprobs": [{"logprob": float}, ...]}, ...]"""
    ents = []
    for t in tokens:
        tops = t.get("top_logprobs") or []
        if not tops:
            continue
        ps = [math.exp(x["logprob"]) for x in tops]
        z = sum(ps)
        if z <= 0:
            continue
        ps = [p / z for p in ps]
        ents.append(-sum(p * math.log(p) for p in ps if p > 0))
    return sum(ents) / len(ents) if ents else None


_installed: tuple[float, set[str]] = (0.0, set())


def ollama_installed(url: str) -> set[str]:
    """Names of the models Ollama has locally (cached for a minute)."""
    global _installed
    import time
    if time.monotonic() - _installed[0] < 60:
        return _installed[1]
    try:
        tags = requests.get(url.rstrip("/") + "/api/tags", timeout=2).json().get("models", [])
        names = {m.get("name", "") for m in tags} | {m.get("model", "") for m in tags}
    except Exception:
        names = set()
    _installed = (time.monotonic(), names)
    return names


def forget_installed() -> None:
    """After a model is downloaded or deleted."""
    global _installed
    _installed = (0.0, _installed[1])


def quality_model(cfg) -> str | None:
    """The configured larger model, if Ollama has it; otherwise None (callers keep the default model)."""
    name = getattr(cfg, "quality_model", "")
    from . import providers
    if (parts := providers.split(name)):          # a cloud model chosen in Settings
        return name if providers.get_key(parts[0]) else None
    if not name or "ollama" not in cfg.providers:
        return None
    return name if name in ollama_installed(cfg.ollama_url) else None


class OllamaLLM:
    name = "ollama"

    def __init__(self, url: str, model: str, timeout: float = 60.0):
        self.url = url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def chat(self, messages, model=None, max_tokens=512, temperature=0.2, want_logprobs=False, num_ctx=None, json_mode=False,
             stop_on_loop=False):
        """stop_on_loop: end the answer early when the model starts repeating the same lines (small models do)."""
        body = {"model": model or self.model, "messages": messages, "stream": current.get() is not None or stop_on_loop,
                "options": {"temperature": temperature, "num_predict": max_tokens}}
        if num_ctx:
            body["options"]["num_ctx"] = num_ctx
        if json_mode:
            body["format"] = "json"
        has_images = any(message.get("images") for message in messages)
        timeout = max(self.timeout, 180) if has_images else self.timeout
        if has_images:
            body["think"] = False
        if want_logprobs:
            body |= {"logprobs": True, "top_logprobs": 5}
        log.debug("ollama POST /api/chat model=%s logprobs=%s", body["model"], want_logprobs)
        try:
            r = requests.post(f"{self.url}/api/chat", json=body, timeout=timeout, stream=body["stream"])
        except requests.ConnectionError as exc:
            raise RuntimeError(f"cannot reach Ollama at {self.url} - is the Ollama app running? ({exc!s:.80})")
        except requests.Timeout:
            raise RuntimeError(f"Ollama did not answer within {timeout:.0f}s (model {body['model']}); "
                               f"raise [llm] timeout_s or use a smaller model")
        if r.status_code == 404 and body["model"] != self.model and not has_images:
            log.warning("Ollama model %s not found; falling back to base model %s "
                        "(run `ollama create` for the column)", body["model"], self.model)
            body["model"] = self.model
            r = requests.post(f"{self.url}/api/chat", json=body, timeout=timeout, stream=body["stream"])
        if r.status_code == 404:
            raise RuntimeError(f"Ollama has no model {body['model']!r} - run: ollama pull {body['model']}")
        if r.status_code >= 400:
            raise RuntimeError(f"Ollama HTTP {r.status_code}: {r.text[:200]}")
        if body["stream"]:
            parts, probs, reason = [], [], None
            with r:
                for line in r.iter_lines(chunk_size=1):
                    checkpoint()
                    if line:
                        chunk = json.loads(line)
                        if chunk.get("error"):
                            raise RuntimeError(chunk["error"])
                        parts.append(chunk.get("message", {}).get("content", ""))
                        if parts[-1] and (emit := answer_sink.get()):
                            emit({"delta": parts[-1]})
                        probs.extend(chunk.get("logprobs") or [])
                        reason = chunk.get("done_reason") or reason
                        if stop_on_loop and "\n" in parts[-1] and repeating("".join(parts[-400:])):
                            log.warning("ollama: the answer repeats itself; stopped it")
                            break                     # closing the stream stops Ollama generating
            data = {"message":{"content":"".join(parts)}, "logprobs":probs, "done_reason":reason}
        else:
            data = r.json()
        ent = _entropy_from_top_logprobs(data.get("logprobs") or []) if want_logprobs else None
        return Generation(data["message"]["content"], self.name, body["model"], ent,
                          truncated=data.get("done_reason") == "length")

    def available_models(self) -> list[str]:
        r = requests.get(f"{self.url}/api/tags", timeout=10)
        r.raise_for_status()
        return [m["name"] for m in r.json().get("models", [])]


def repeating(text: str, times: int = 6) -> bool:
    """The text ends with the same line, or the same group of 2-3 lines, `times` times in a row."""
    lines = [l.strip() for l in text.rstrip("\n").split("\n")]
    for period in (1, 2, 3):
        tail = lines[-period * times:]
        if len(tail) < period * times or sum(len(l) for l in tail[:period]) < 12:
            continue
        group = tail[:period]
        if all(tail[i:i + period] == group for i in range(0, len(tail), period)):
            return True
    return False


def _openai_messages(messages: list[dict]) -> list[dict]:
    """Ollama-style messages (pictures in "images" as base64) in the OpenAI format."""
    out = []
    for m in messages:
        if not m.get("images"):
            out.append({"role": m["role"], "content": m.get("content", "")})
            continue
        parts = [{"type": "text", "text": m.get("content", "")}]
        parts += [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}} for b64 in m["images"]]
        out.append({"role": m["role"], "content": parts})
    return out


class OpenAICompatLLM:
    def __init__(self, name: str, base_url: str, model: str, api_key_env: str, timeout: float = 60.0, key=None,
                 headers=None):
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key_env = api_key_env
        self.timeout = timeout
        self._key = key                    # a function giving the key (from the credential store), or None
        self._headers = headers or (lambda key: {"Authorization": f"Bearer {key}"})

    def chat(self, messages, model=None, max_tokens=512, temperature=0.2, want_logprobs=False, json_mode=False, **_ignored):
        key = (self._key() if self._key else "") or os.environ.get(self.api_key_env, "")
        if not key:
            raise RuntimeError(f"no API key for {self.name} (add one in Settings, or set {self.api_key_env})")
        emit = answer_sink.get()
        body = {"model": model or self.model, "messages": _openai_messages(messages),
                "max_tokens": max_tokens, "temperature": temperature, "stream": bool(emit)}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        r = requests.post(f"{self.base_url}/chat/completions", timeout=max(self.timeout, 120),
                          headers=self._headers(key), json=body, stream=bool(emit))
        if r.status_code >= 400:
            raise RuntimeError(f"{self.name} HTTP {r.status_code}: {r.text[:240]}")
        if emit:
            parts, reason = [], None
            with r:
                for line in r.iter_lines(chunk_size=1):
                    checkpoint()
                    if not line.startswith(b"data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == b"[DONE]":
                        break
                    event = json.loads(payload)
                    if "error" in event:
                        raise RuntimeError(str(event["error"]))
                    for choice in event.get("choices", []):
                        reason = choice.get("finish_reason") or reason
                        part = choice["delta"].get("content")
                        if part:
                            parts.append(part)
                            emit({"delta": part})
            return Generation("".join(parts), self.name, model or self.model, truncated=reason == "length")
        data = r.json()
        choice = data["choices"][0]
        return Generation(choice["message"]["content"], self.name, model or self.model,
                          truncated=choice.get("finish_reason") == "length")


class EchoLLM:
    """Answers by quoting the first context sentence; reports a configurable entropy."""
    name = "echo"

    def __init__(self, entropy: float | None = 2.0):
        self.entropy = entropy
        self.calls: list[list[dict]] = []

    def chat(self, messages, model=None, max_tokens=512, temperature=0.2, want_logprobs=False):
        self.calls.append(messages)
        user = messages[-1]["content"]
        if "CONTEXT:" in user:
            ctx = user.split("CONTEXT:", 1)[1].split("QUESTION:", 1)[0].strip()
            first = ctx.split("\n")[0].lstrip("[0123456789] ").strip()
            return Generation(f"Based on the sources: {first[:300]}", self.name, "echo",
                              self.entropy if want_logprobs else None)
        return Generation("I am not certain.", self.name, "echo",
                          self.entropy if want_logprobs else None)


class LLMChain:
    """Try providers in order; remember errors for the debug panel."""

    def __init__(self, providers: list[LLM]):
        if not providers:
            raise ValueError("No LLM providers configured")
        self.pnn_models = {}
        self.providers = providers
        self.last_errors: list[str] = []

    @property
    def primary(self) -> LLM:
        return self.providers[0]

    def cloud(self, provider: str) -> "OpenAICompatLLM":
        from . import providers
        spec = providers.CLOUD[provider]
        return OpenAICompatLLM(provider, spec["base"], "", spec["env"], self.primary_timeout(),
                               key=lambda: providers.get_key(provider), headers=lambda k: providers._headers(provider, k))

    def primary_timeout(self) -> float:
        return getattr(self.primary, "timeout", 60.0)

    def local(self):
        return next((p for p in self.providers if p.name == "ollama"), self.primary)

    def route(self, messages, model=None, **kw) -> Generation:
        """One model, as asked: a cloud model ("cloud:openai:gpt-4o-mini") from its provider, else the local
        Ollama model. If the cloud model fails, the local model answers instead."""
        from . import providers
        if (parts := providers.split(model or "")):
            try:
                return self.cloud(parts[0]).chat(messages, model=parts[1], **kw)
            except Stopped:
                raise
            except Exception as exc:
                log.warning("cloud model %s failed, answering locally: %s", model, exc)
                if emit := answer_sink.get():
                    emit({"reset": True})
                self.last_errors = [f"{model}: {exc!s:.200}"]
                model = None
        return self.local().chat(messages, model=model, **kw)

    def finish(self, messages, gen: Generation, model=None, rounds: int = 3, **kw) -> Generation:
        """Continue an answer that stopped at max_tokens (a list of 10 questions doesn't fit in 512 tokens),
        up to `rounds` more times. Ollama carries on from the unfinished reply itself; other providers are asked to."""
        text, errors = gen.text, list(self.last_errors)
        while gen.truncated and rounds and text.strip():
            rounds -= 1
            more = [*messages, {"role": "assistant", "content": text}]
            if gen.provider != "ollama":
                more.append({"role": "user", "content": "Continue exactly where you stopped, without repeating anything."})
            log.info("answer reached the token limit; continuing it (%d chars so far)", len(text))
            gen = self.chat(more, model=model, **kw)
            text += gen.text
        self.last_errors = errors
        return replace(gen, text=text)

    def chat(self, messages, model=None, **kw) -> Generation:
        self.last_errors = []
        from . import providers
        if providers.split(model or ""):
            return self.route(messages, model, **kw)
        if model in self.pnn_models:
            from .pnn_runtime import generate
            return generate(*self.pnn_models[model], messages, model, **kw)
        for i, p in enumerate(self.providers):
            try:
                # a column-specific model name only applies to the local provider
                return p.chat(messages, model=model if i == 0 and p.name == "ollama" else None, **kw)
            except Stopped:
                raise
            except Exception as exc:
                if emit := answer_sink.get():
                    emit({"reset": True})
                log.warning("LLM provider %s failed: %s", p.name, exc)
                self.last_errors.append(f"{p.name}: {exc!s:.160}")
        raise RuntimeError("All LLM providers failed: " + " | ".join(self.last_errors))


def make_llm(cfg) -> LLMChain:
    out: list[LLM] = []
    for name in cfg.providers:
        if name == "ollama":
            out.append(OllamaLLM(cfg.ollama_url, cfg.ollama_model, cfg.timeout_s))
        elif name == "groq":
            from . import providers
            out.append(OpenAICompatLLM("groq", "https://api.groq.com/openai/v1", cfg.groq_model,
                                       "GROQ_API_KEY", cfg.timeout_s, key=lambda: providers.get_key("groq")))
        elif name == "openrouter":
            from . import providers
            out.append(OpenAICompatLLM("openrouter", "https://openrouter.ai/api/v1", cfg.openrouter_model,
                                       "OPENROUTER_API_KEY", cfg.timeout_s, key=lambda: providers.get_key("openrouter")))
        elif name == "echo":
            out.append(EchoLLM())
    return LLMChain(out)
