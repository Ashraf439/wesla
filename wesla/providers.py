"""Models from the cloud (API keys) and the choices made on WESLA's Settings page.

API keys are kept in the system's credential store through `keyring` (Windows Credential Manager, the
macOS Keychain, or the Secret Service on Linux), never in a file in WESLA's folder, so they can't be
committed or shared by accident. An environment variable (OPENAI_API_KEY, ...) works too.

Every provider below speaks the OpenAI chat-completions format. A cloud model is named
"cloud:<provider>:<model>" in the model picker and in settings, e.g. "cloud:openai:gpt-4o-mini".
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import requests

from .home import find_home
from .log import get_logger

log = get_logger(__name__)
KEYRING_SERVICE = "wesla"
PREFIX = "cloud:"

CLOUD = {
    "openai": dict(name="OpenAI", base="https://api.openai.com/v1", env="OPENAI_API_KEY",
                   keys="https://platform.openai.com/api-keys", chat=r"^(gpt-|o\d|chatgpt)"),
    "anthropic": dict(name="Anthropic (Claude)", base="https://api.anthropic.com/v1", env="ANTHROPIC_API_KEY",
                      keys="https://console.anthropic.com/settings/keys", chat=r"^claude"),
    "gemini": dict(name="Google Gemini", base="https://generativelanguage.googleapis.com/v1beta/openai", env="GEMINI_API_KEY",
                   keys="https://aistudio.google.com/apikey", chat=r"^gemini"),
    "groq": dict(name="Groq", base="https://api.groq.com/openai/v1", env="GROQ_API_KEY",
                 keys="https://console.groq.com/keys", chat=r"^(?!whisper|distil-whisper|playai)"),
    "openrouter": dict(name="OpenRouter", base="https://openrouter.ai/api/v1", env="OPENROUTER_API_KEY",
                       keys="https://openrouter.ai/keys", chat=r""),
    "mistral": dict(name="Mistral", base="https://api.mistral.ai/v1", env="MISTRAL_API_KEY",
                    keys="https://console.mistral.ai/api-keys", chat=r"^(?!mistral-embed|codestral-embed|mistral-moderation|mistral-ocr)"),
    "deepseek": dict(name="DeepSeek", base="https://api.deepseek.com/v1", env="DEEPSEEK_API_KEY",
                     keys="https://platform.deepseek.com/api_keys", chat=r""),
    "xai": dict(name="xAI (Grok)", base="https://api.x.ai/v1", env="XAI_API_KEY",
                keys="https://console.x.ai/", chat=r"^grok"),
    "together": dict(name="Together AI", base="https://api.together.xyz/v1", env="TOGETHER_API_KEY",
                     keys="https://api.together.ai/settings/api-keys", chat=r""),
}


class ProviderError(RuntimeError):
    pass


# ---------- settings.json ----------
_lock = threading.Lock()


def settings_path() -> Path:
    return find_home() / "settings.json"


def load_settings() -> dict:
    try:
        return json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(changes: dict) -> dict:
    with _lock:
        data = load_settings()
        for key, value in changes.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        path = settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(path)
        return data


ROLES = {   # settings key -> config.llm field
    "chat": "quality_model", "code": "code_model", "vision": "ollama_vision_model", "base": "ollama_model",
}


def apply_settings(cfg) -> None:
    """The models chosen in Settings override config.toml."""
    for role, value in (load_settings().get("roles") or {}).items():
        if role in ROLES and isinstance(value, str) and value:
            setattr(cfg.llm, ROLES[role], value)


# ---------- keys ----------
def _keyring():
    try:
        import keyring
        return keyring
    except ImportError:
        return None


def get_key(provider: str) -> str:
    spec = CLOUD[provider]
    if os.environ.get(spec["env"]):
        return os.environ[spec["env"]]
    ring = _keyring()
    if ring:
        try:
            return ring.get_password(KEYRING_SERVICE, provider) or ""
        except Exception as exc:              # no usable credential store on this system
            log.warning("keyring: %s", exc)
    return ""


def set_key(provider: str, key: str) -> None:
    ring = _keyring()
    if not ring:
        raise ProviderError("WESLA can't save keys: the keyring package isn't installed (pip install keyring).")
    try:
        if key:
            ring.set_password(KEYRING_SERVICE, provider, key)
        else:
            try:
                ring.delete_password(KEYRING_SERVICE, provider)
            except Exception:
                pass
    except Exception as exc:
        raise ProviderError(f"This system has no credential store WESLA can use ({exc}). "
                            f"Set the {CLOUD[provider]['env']} environment variable instead.")


def key_source(provider: str) -> str:
    if os.environ.get(CLOUD[provider]["env"]):
        return "environment"
    return "saved" if get_key(provider) else ""


# ---------- talking to a provider ----------
def _headers(provider: str, key: str) -> dict:
    headers = {"Authorization": f"Bearer {key}"}
    if provider == "anthropic":
        headers |= {"x-api-key": key, "anthropic-version": "2023-06-01"}
    if provider == "openrouter":
        headers |= {"X-Title": "WESLA"}
    return headers


def list_models(provider: str, key: str | None = None) -> list[str]:
    """The provider's chat models, to choose from. Checks the key too."""
    import re
    key = key or get_key(provider)
    if not key:
        raise ProviderError("Add an API key first.")
    spec = CLOUD[provider]
    try:
        r = requests.get(f"{spec['base']}/models", headers=_headers(provider, key), timeout=20)
    except requests.RequestException as exc:
        raise ProviderError(f"Couldn't reach {spec['name']}: {exc!s:.120}")
    if r.status_code in (401, 403):
        raise ProviderError(f"{spec['name']} didn't accept this key.")
    if r.status_code >= 400:
        raise ProviderError(f"{spec['name']} answered {r.status_code}: {r.text[:160]}")
    names = [m.get("id", "").removeprefix("models/") for m in r.json().get("data", [])]
    pattern = re.compile(spec["chat"], re.I)
    skip = re.compile(r"embed|tts|whisper|transcribe|audio|realtime|image|dall-e|moderation|search|computer-use|guard", re.I)
    return sorted({n for n in names if n and pattern.search(n) and not skip.search(n)})


def split(model: str) -> tuple[str, str] | None:
    """'cloud:openai:gpt-4o-mini' -> ('openai', 'gpt-4o-mini')."""
    if not model or not model.startswith(PREFIX):
        return None
    provider, _, name = model[len(PREFIX):].partition(":")
    return (provider, name) if provider in CLOUD and name else None


def chosen_models() -> list[str]:
    """Cloud models the user picked in Settings, for the model picker (only those with a key)."""
    out = []
    for provider, entry in (load_settings().get("cloud") or {}).items():
        if provider in CLOUD and get_key(provider):
            out += [f"{PREFIX}{provider}:{m}" for m in entry.get("models", [])]
    return out


def label(model: str) -> str:
    parts = split(model)
    return f"{parts[1]} · {CLOUD[parts[0]]['name']}" if parts else model
