"""`wesla train`: train WESLA's adapters on this computer's NVIDIA GPU with one command.

The first run sets up a separate Python environment (.venv-train next to WESLA's data) with the
CUDA build of PyTorch that this computer's driver can run, and checks the GPU really works in it.
The app's own environment is never touched: it keeps its CPU PyTorch, so the app keeps working
whatever happens to the training setup. Later runs reuse the environment and start at once.

A run: free the GPU memory Ollama holds -> train on data/train_queue.jsonl -> import the result
(the same as `wesla sync runs/wesla`). Restart WESLA afterwards to use the new adapters.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# CUDA builds of PyTorch, newest first, with the driver CUDA version each one needs
# (nvidia-smi prints the newest CUDA the driver supports). pip picks the newest PyTorch in the index.
CUDA_BUILDS = [((13, 0), "cu130"), ((12, 6), "cu126"), ((12, 4), "cu124"), ((11, 8), "cu118")]
TORCH_INDEX = "https://download.pytorch.org/whl/{}"
# requirements-train.txt, kept here because an installed WESLA has no checkout to read it from
TRAIN_PACKAGES = ["transformers>=4.44", "peft>=0.12", "accelerate>=0.33", "safetensors>=0.4",
                  "datasets>=2.20", "sentence-transformers>=3.0", "huggingface_hub>=0.24", "numpy>=1.26"]
READY = "wesla-train-ready.json"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

GPU_CHECK = """
import json, torch
assert torch.cuda.is_available(), "PyTorch can't see a CUDA GPU"
x = torch.randn(1024, 1024, device="cuda", dtype=torch.float16)
torch.cuda.synchronize()
assert torch.isfinite((x @ x).float().sum()).item()
props = torch.cuda.get_device_properties(0)
print(json.dumps({"torch": torch.__version__, "cuda": torch.version.cuda,
                  "gpu": props.name, "vram_gb": round(props.total_memory / 2**30, 1)}))
"""


class TrainError(RuntimeError):
    """A step failed; the message says what to do."""


def say(text: str) -> None:
    print(text, flush=True)


# ---------------------------------------------------------------- the GPU and its driver
def driver_cuda(smi_output: str | None = None) -> tuple[int, int] | None:
    """Newest CUDA version the NVIDIA driver supports, from nvidia-smi; None without an NVIDIA GPU."""
    if smi_output is None:
        smi = shutil.which("nvidia-smi") or (r"C:\Windows\System32\nvidia-smi.exe" if os.name == "nt" else None)
        if not smi or not Path(smi).exists():
            return None
        try:
            smi_output = subprocess.run([smi], capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW).stdout
        except (OSError, subprocess.TimeoutExpired):
            return None
    found = re.search(r"CUDA Version:\s*(\d+)\.(\d+)", smi_output or "")
    return (int(found[1]), int(found[2])) if found else None


def cuda_build(cuda: tuple[int, int] | None) -> str | None:
    """The PyTorch build for this driver: the newest one it supports, or None if it is too old."""
    if cuda is None:
        return None
    return next((build for needs, build in CUDA_BUILDS if cuda >= needs), None)


def batch_settings(vram_gb: float) -> list[str]:
    """Fit the 1B model's training in the GPU's memory: smaller batches, same effective batch of 16."""
    if vram_gb < 7:
        return ["--batch-size", "2", "--grad-accum", "8"]
    if vram_gb < 11:
        return ["--batch-size", "4", "--grad-accum", "4"]
    return ["--batch-size", "8", "--grad-accum", "2"]


# ---------------------------------------------------------------- the training environment
def env_python(env: Path) -> Path:
    return env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _uv() -> str | None:
    beside = Path(sys.executable).with_name("uv.exe" if os.name == "nt" else "uv")
    return str(beside) if beside.exists() else shutil.which("uv")


def _run(cmd: list[str], what: str, **kw) -> None:
    say(f"  {what} ...")
    done = subprocess.run(cmd, **kw)
    if done.returncode != 0:
        raise TrainError(f"{what} failed (exit code {done.returncode}). The messages above say why.")


def check_gpu(python: Path) -> dict:
    """Run a small CUDA computation in a separate process, so a driver crash can't take WESLA down."""
    try:
        done = subprocess.run([str(python), "-c", GPU_CHECK], capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        raise TrainError("The GPU check took over 5 minutes. Restart the computer and try again.")
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip().splitlines()[-1:] or [f"exit code {done.returncode}"]
        raise TrainError("PyTorch couldn't use the GPU: " + detail[0] +
                         "\nUpdate the NVIDIA driver (https://www.nvidia.com/drivers), then run: wesla train --reinstall")
    return json.loads(done.stdout.strip().splitlines()[-1])


def prepare_env(env: Path, build: str, reinstall: bool = False) -> dict:
    """Create or reuse the training environment. Returns what the GPU check found."""
    marker = env / READY
    if reinstall and env.exists():
        say(f"Removing the old training environment in {env} ...")
        shutil.rmtree(env)
    if marker.exists():
        ready = json.loads(marker.read_text(encoding="utf-8"))
        if ready.get("build") == build and env_python(env).exists():
            return ready
    say(f"Setting up GPU training in {env} (once; downloads about 3 GB) ...")
    uv = _uv()
    python = env_python(env)
    base = getattr(sys, "_base_executable", sys.executable)   # the real Python, not the app's environment
    if not python.exists():
        if uv:
            _run([uv, "venv", "--python", base, str(env)], "Creating the environment")
        else:
            _run([base, "-m", "venv", str(env)], "Creating the environment")
    install = [uv, "pip", "install", "--python", str(python)] if uv else [str(python), "-m", "pip", "install"]
    _run([*install, "torch", "--index-url", TORCH_INDEX.format(build)], f"Installing PyTorch for CUDA ({build})")
    _run([*install, *TRAIN_PACKAGES], "Installing the training libraries")
    say("  Checking the GPU ...")
    found = check_gpu(python)
    ready = {**found, "build": build}
    marker.write_text(json.dumps(ready), encoding="utf-8")
    return ready


def trainer_path(env: Path) -> Path:
    """A fresh copy of WESLA's trainer package for the environment. The app's own folder isn't put on
    the training path, because it holds the app's CPU PyTorch."""
    import trainer
    target = env / "wesla-trainer"
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(Path(trainer.__file__).parent, target / "trainer",
                    ignore=shutil.ignore_patterns("__pycache__"))
    return target


# ---------------------------------------------------------------- around the run
def free_gpu_memory(ollama_url: str) -> None:
    """Ollama keeps models in GPU memory; unload them (it reloads one on the next question)."""
    try:
        import requests
        base = ollama_url.rstrip("/")
        for model in requests.get(base + "/api/ps", timeout=3).json().get("models", []):
            requests.post(base + "/api/generate", json={"model": model["name"], "keep_alive": 0}, timeout=15)
            say(f"  Unloaded {model['name']} from the GPU")
    except Exception:
        pass                                    # Ollama not running: nothing holds the GPU


def queued_items(queue: Path) -> int:
    if not queue.exists():
        return 0
    with open(queue, encoding="utf-8") as fh:
        return sum(1 for line in fh if line.strip())


def option(extra: list[str], name: str, default: str) -> str:
    """The value of a trainer option given after --, in either form: --name value or --name=value."""
    for i, arg in enumerate(extra):
        if arg == name and i + 1 < len(extra):
            return extra[i + 1]
        if arg.startswith(name + "="):
            return arg.split("=", 1)[1]
    return default


def train(cfg, extra: list[str], *, setup_only=False, dry_run=False, reinstall=False, cpu=False,
          workdir="runs/wesla") -> int:
    home = Path.cwd()                            # main() has moved to WESLA's folder
    workdir = option(extra, "--workdir", workdir)   # the run to import is the one trained
    env = home / ".venv-train"
    queue = Path(cfg.data_dir) / "train_queue.jsonl"
    try:
        if dry_run:                              # planning needs no GPU and no new environment
            python, path = Path(sys.executable), None
            settings = []
        elif cpu:
            say("Training on the processor (slow: hours instead of minutes).")
            python, path, settings = Path(sys.executable), None, []
        else:
            cuda = driver_cuda()
            if cuda is None:
                raise TrainError("No NVIDIA GPU was found (nvidia-smi didn't answer). Training needs one, or run "
                                 "it on Kaggle (notebooks/kaggle_trainer.ipynb), or use: wesla train --cpu")
            build = cuda_build(cuda)
            if build is None:
                raise TrainError(f"This NVIDIA driver supports CUDA {cuda[0]}.{cuda[1]}, older than any current "
                                 "PyTorch. Update the driver: https://www.nvidia.com/drivers")
            ready = prepare_env(env, build, reinstall)
            say(f"GPU ready: {ready['gpu']} ({ready['vram_gb']} GB), PyTorch {ready['torch']} with CUDA {ready['cuda']}")
            if setup_only:
                say("Setup done. Train any time with: wesla train")
                return 0
            python, path = env_python(env), trainer_path(env)
            settings = batch_settings(float(ready["vram_gb"]))
        if setup_only:
            say("Nothing to set up for this choice.")
            return 0
        items = queued_items(queue)
        if not items and not any(a.startswith("--queue") or a.startswith("--hf-queue") for a in extra):
            raise TrainError(f"Nothing to train: {queue} is empty. WESLA queues answers worth learning as you use it.")
        if not dry_run and not cpu:
            free_gpu_memory(cfg.llm.ollama_url)
        command = [str(python), "-m", "trainer.train", "--queue", str(queue), "--workdir", workdir,
                   *settings, *(["--dry-run"] if dry_run else []), *extra]
        say(f"{'Planning' if dry_run else 'Training'} from the training queue ({items} entries) ...")
        environment = {**os.environ, "PYTHONUTF8": "1", "HF_HUB_DISABLE_SYMLINKS_WARNING": "1",
                       "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True"}
        if path:
            environment["PYTHONPATH"] = str(path)
            environment.pop("PYTHONHOME", None)
        done = subprocess.run(command, env=environment)
        if done.returncode != 0:
            raise TrainError(f"Training stopped with exit code {done.returncode}. "
                             f"Its log is in {Path(workdir) / 'train.log'}.")
        if dry_run:
            return 0
        if not (Path(workdir) / "trained.json").exists():
            say("The run made no changes to import (see the plan above).")
            return 0
        say("Importing the result into WESLA ...")
        from .agent import WESLA
        say(f"  {WESLA(cfg).sync_training_results(workdir)}")
        say("Done. Restart WESLA (Quit Wesla in its sidebar, then start it again) to use the new adapters.")
        return 0
    except TrainError as error:
        say(f"\n{error}")
        return 1
