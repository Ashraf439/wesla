"""Where WESLA keeps its settings and data.

- WESLA_HOME, when set.
- A source checkout (this folder has config.toml next to the wesla package): that folder, as before.
- Otherwise (installed with the installer or pip): ~/.wesla, e.g. C:\\Users\\you\\.wesla on Windows.

The folder holds config.toml (written from the defaults on first run), settings.json (choices made in
WESLA's Settings page), data/ (memory, chats' files, runs, models WESLA downloads) and logs. API keys are
not kept here: they go to the system's credential store (see providers.py).
"""
from __future__ import annotations

import os
import shutil
from functools import lru_cache
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent


def _checkout(folder: Path) -> bool:
    return (folder / "config.toml").is_file() and (folder / "wesla" / "__init__.py").is_file()


@lru_cache(maxsize=1)
def find_home() -> Path:
    if os.environ.get("WESLA_HOME"):
        return Path(os.environ["WESLA_HOME"]).expanduser().resolve()
    for folder in (Path.cwd(), PACKAGE.parent):
        if _checkout(folder):
            return folder.resolve()
    return (Path.home() / ".wesla").resolve()


def data_dir() -> Path:
    return find_home() / "data"


def prepare(home: Path | None = None) -> Path:
    """Make the home folder ready: the folder, a config.toml, and model caches inside it."""
    home = home or find_home()
    (home / "data").mkdir(parents=True, exist_ok=True)
    config = home / "config.toml"
    if not config.exists():
        shutil.copyfile(PACKAGE / "default_config.toml", config)
    # Hugging Face models (embeddings, NLI, Whisper, pictures) stay inside WESLA's folder
    if "HF_HOME" not in os.environ:
        local = home / ".venv" / "huggingface"
        os.environ["HF_HOME"] = str(local if local.exists() else home / "data" / "huggingface")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS", "1")
    os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")
    os.environ.setdefault("GRADIO_SERVER_NAME", "127.0.0.1")
    os.environ.setdefault("PYTHONUTF8", "1")
    return home
