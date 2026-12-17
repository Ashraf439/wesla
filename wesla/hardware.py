"""What this computer has, and which models suit it.

scan()     the processor, memory, graphics cards with their own memory (VRAM), and the free disk space where Ollama
           keeps models. Windows, macOS and Linux; nothing is installed and nothing leaves the computer.
suggest()  for each job (everyday answers, careful answers, code, photos) the strongest model this computer runs
           well, with a plain reason for every model it doesn't suggest.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from .log import get_logger

log = get_logger(__name__)
GiB = 2**30
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# Every model WESLA suggests, best first within a job. size: the download in GB, from Ollama's registry.
CATALOG = [
    dict(name="llama3.2:1b", size=1.32, role="base", why="Quick replies, and WESLA's learning model: needed for learning."),
    dict(name="gemma3:27b", size=17.41, role="chat", why="The strongest answers here, and reads photos."),
    dict(name="gemma3:12b", size=8.16, role="chat", why="Very good answers for health, documents and long questions; reads photos."),
    dict(name="llama3.1:8b", size=4.92, role="chat", why="Strong answers for health, documents and long questions."),
    dict(name="gemma3:4b", size=3.35, role="chat", why="Good answers and can read photos."),
    dict(name="llama3.2:3b", size=2.02, role="chat", why="Better answers for health, documents and longer questions."),
    dict(name="qwen2.5-coder:32b", size=19.85, role="code", why="The strongest code model here: plans and fixes large programs."),
    dict(name="qwen2.5-coder:14b", size=8.99, role="code", why="Writes and fixes bigger programs well."),
    dict(name="qwen2.5-coder:7b", size=4.68, role="code", why="Stronger coding."),
    dict(name="qwen2.5-coder:3b", size=1.93, role="code", why="Writes and fixes code."),
    dict(name="qwen2.5-coder:1.5b", size=0.99, role="code", why="Small code model for short programs."),
    dict(name="qwen3-vl:8b-instruct", size=6.19, role="vision", why="Reads photos, screenshots and medicine packs in detail."),
    dict(name="qwen3-vl:4b-instruct", size=3.34, role="vision", why="Reads photos, screenshots and medicine packs."),
    dict(name="qwen3-vl:2b-instruct", size=1.93, role="vision", why="Reads photos, screenshots and medicine packs."),
]
JOBS = {"base": "everyday answers", "chat": "careful answers", "code": "code", "vision": "photos"}
for _m in CATALOG:
    _m["need"] = round(_m["size"] * 1.2 + 1, 1)      # memory while it answers: the weights plus room for the conversation


def _run(cmd: list[str], timeout: float = 8) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=NO_WINDOW)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""


def _tidy(name: str) -> str:
    name = re.sub(r"\((R|TM|C)\)|®|™", "", name, flags=re.I)
    name = re.sub(r"\s+(CPU|Processor)\b|\s+@\s*[\d.]+\s*GHz|\s+with Radeon.*$|\s+\d+-Core.*$", "", name, flags=re.I)
    return re.sub(r"\s{2,}", " ", name).strip()


# ---------- processor ----------
def _cpu_name() -> str:
    system = platform.system()
    if system == "Windows":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return _tidy(winreg.QueryValueEx(key, "ProcessorNameString")[0])
        except OSError:
            pass
    elif system == "Darwin":
        if name := _run(["sysctl", "-n", "machdep.cpu.brand_string"]).strip():
            return _tidy(name)
    else:
        try:
            for line in Path("/proc/cpuinfo").read_text(errors="replace").splitlines():
                if line.lower().startswith(("model name", "hardware")):
                    return _tidy(line.split(":", 1)[1])
        except OSError:
            pass
    return platform.processor() or platform.machine() or "Unknown processor"


# ---------- graphics cards ----------
def _vendor(name: str) -> str:
    n = name.lower()
    if re.search(r"nvidia|geforce|quadro|tesla|\brtx\b|\bgtx\b", n):
        return "nvidia"
    if re.search(r"\bamd\b|radeon|\bati\b", n):
        return "amd"
    if "intel" in n or re.search(r"\b(uhd|iris|arc)\b", n):
        return "intel"
    if "apple" in n:
        return "apple"
    return "other"


def _nvidia() -> list[dict]:
    exe = shutil.which("nvidia-smi") or next((p for p in (r"C:\Windows\System32\nvidia-smi.exe",
                                                          r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe") if os.path.exists(p)), None)
    if not exe:
        return []
    gpus = []
    for line in _run([exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]).splitlines():
        name, _, total = line.rpartition(",")
        try:
            gpus.append(dict(name=_tidy(name), vendor="nvidia", vram_gb=round(float(total) / 1024, 1)))
        except ValueError:
            continue
    return gpus


def _windows_gpus() -> list[dict]:
    """The graphics cards Windows has now, with their own memory from the driver (Windows' own list stops at 4 GB)."""
    out = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                "Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM,PNPDeviceID | ConvertTo-Json -Compress"], timeout=15)
    try:
        found = json.loads(out) if out.strip() else []
    except ValueError:
        found = []
    found = [found] if isinstance(found, dict) else found
    memory = {}
    try:
        import winreg
        base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as cls:
            for i in range(64):
                try:
                    sub = winreg.EnumKey(cls, i)
                except OSError:
                    break
                if not sub.isdigit():
                    continue
                try:
                    with winreg.OpenKey(cls, sub) as key:
                        name = winreg.QueryValueEx(key, "DriverDesc")[0]
                        size = None
                        for value in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                size = winreg.QueryValueEx(key, value)[0]
                                break
                            except OSError:
                                continue
                except OSError:
                    continue
                if isinstance(size, bytes):
                    size = int.from_bytes(size[:8], "little")
                if isinstance(size, int) and size > 0:
                    memory[name] = max(memory.get(name, 0), size)
    except Exception:
        pass
    gpus = []
    for card in found:
        name = (card or {}).get("Name") or ""
        if not name or re.search(r"basic display|remote|virtual|parsec|idd|mirror|citrix", name, re.I):
            continue
        size = memory.get(name) or (card.get("AdapterRAM") or 0)
        gpus.append(dict(name=_tidy(name), vendor=_vendor(name), vram_gb=round(size / GiB, 1) if size else None))
    return gpus


def _linux_gpus() -> list[dict]:
    gpus = []
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]")):
        dev = card / "device"
        try:
            vendor = (dev / "vendor").read_text().strip()
        except OSError:
            continue
        if vendor == "0x1002":                                          # AMD; NVIDIA comes from nvidia-smi
            try:
                vram = int((dev / "mem_info_vram_total").read_text()) / GiB
            except (OSError, ValueError):
                vram = None
            gpus.append(dict(name="AMD Radeon graphics", vendor="amd", vram_gb=round(vram, 1) if vram else None))
        elif vendor == "0x8086":
            gpus.append(dict(name="Intel graphics", vendor="intel", vram_gb=None))
    return gpus


def _gpus(cpu: str) -> list[dict]:
    system = platform.system()
    if system == "Darwin":
        if platform.machine() == "arm64":
            return [dict(name=f"{cpu} GPU", vendor="apple", vram_gb=None, unified=True)]
        return []
    nvidia = _nvidia()
    others = _windows_gpus() if system == "Windows" else _linux_gpus()
    if nvidia:                                                          # nvidia-smi has the exact memory
        others = [g for g in others if g["vendor"] != "nvidia"]
    return nvidia + others


def _judge(gpu: dict) -> dict:
    """Whether Ollama can run models on this card, and why not."""
    vram, vendor = gpu.get("vram_gb"), gpu["vendor"]
    if vendor == "apple":
        return dict(gpu, usable=True, note="runs the models, using the shared memory")
    if vendor in ("nvidia", "amd") and vram and vram >= 3.5:
        extra = "" if vendor == "nvidia" else " (if Ollama supports this card: most Radeon RX 6000 and newer)"
        return dict(gpu, usable=True, note="runs the models" + extra)
    if vendor in ("nvidia", "amd"):
        return dict(gpu, usable=False, note="too little memory of its own for models, so they run on the processor" if vram
                    else "built into the processor, so models run on the processor")
    return dict(gpu, usable=False, note="not used by Ollama, so models run on the processor")


# ---------- disk ----------
def models_dir() -> Path:
    return Path(os.environ["OLLAMA_MODELS"]) if os.environ.get("OLLAMA_MODELS") else Path.home() / ".ollama" / "models"


def _disk(path: Path) -> dict:
    p = path
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        use = shutil.disk_usage(p)
    except OSError:
        return dict(path=str(path), drive="", free_gb=None, total_gb=None)
    return dict(path=str(path), drive=p.anchor.rstrip("\\/") or "/", free_gb=round(use.free / GiB, 1), total_gb=round(use.total / GiB, 1))


# ---------- the whole computer ----------
@lru_cache(maxsize=1)
def _fixed() -> dict:
    """What doesn't change while WESLA runs. Reading the graphics cards takes about a second, so once."""
    cpu = _cpu_name()
    try:
        import psutil
        cores, threads, ram = psutil.cpu_count(logical=False), psutil.cpu_count(), psutil.virtual_memory().total / GiB
    except Exception:
        cores = threads = os.cpu_count()
        ram = 0.0
    try:
        gpus = [_judge(g) for g in _gpus(cpu)]
    except Exception as e:
        log.warning("couldn't read the graphics cards: %s", e)
        gpus = []
    system = platform.system()
    os_name = {"Darwin": "macOS " + platform.mac_ver()[0]}.get(system, f"{system} {platform.release()}")
    if system == "Windows" and platform.release() == "10" and int(platform.version().split(".")[-1] or 0) >= 22000:
        os_name = "Windows 11"
    return dict(os=os_name.strip(), cpu=dict(name=cpu, cores=cores or threads or 0, threads=threads or cores or 0),
                ram_gb=round(ram, 1), gpus=gpus)


def scan() -> dict:
    hw = dict(_fixed())
    try:
        import psutil
        hw["ram_free_gb"] = round(psutil.virtual_memory().available / GiB, 1)
    except Exception:
        hw["ram_free_gb"] = None
    hw["disk"] = _disk(models_dir())
    usable = sorted((g for g in hw["gpus"] if g["usable"]), key=lambda g: g.get("vram_gb") or 0, reverse=True)
    hw["gpu"] = usable[0] if usable else None
    hw["runs_on"] = "apple" if hw["gpu"] and hw["gpu"]["vendor"] == "apple" else "gpu" if hw["gpu"] else "cpu"
    return hw


def summary(hw: dict) -> list[tuple[str, str]]:
    """The scan as label and text lines, for the page and the terminal."""
    cpu = hw["cpu"]
    lines = [("Processor", f"{cpu['name']} ({cpu['cores']} cores, {cpu['threads']} threads)" if cpu["cores"] else cpu["name"]),
             ("Memory", f"{hw['ram_gb']:g} GB" + (f" ({hw['ram_free_gb']:g} GB free now)" if hw.get("ram_free_gb") else ""))]
    if not hw["gpus"]:
        lines.append(("Graphics", "none found: models run on the processor"))
    for g in hw["gpus"]:
        own = g.get("vram_gb") and g["vendor"] in ("nvidia", "amd") and g["vram_gb"] >= 1
        lines.append(("Graphics", f"{g['name']}" + (f" with {g['vram_gb']:g} GB of its own" if own else "") + f" ({g['note']})"))
    d = hw["disk"]
    if d.get("free_gb") is not None:
        lines.append(("Disk", f"{d['free_gb']:g} GB free on {d['drive']} (where Ollama keeps models)"))
    lines.append(("System", hw["os"]))
    return lines


# ---------- which models ----------
def _cpu_size_cap(hw: dict) -> float:
    """The biggest model (download GB) that still answers at a comfortable speed on the processor alone."""
    ram, cores = hw["ram_gb"], hw["cpu"]["cores"] or 4
    if ram and ram < 6:
        return 1.4
    if ram >= 24 and cores >= 8:
        return 5.0
    return 2.1


def suggest(hw: dict, installed: set[str] | frozenset = frozenset()) -> dict:
    ram, gpu, runs_on = hw["ram_gb"] or 8.0, hw["gpu"], hw["runs_on"]
    free = hw["disk"].get("free_gb")
    if runs_on == "gpu":
        fast, room = gpu["vram_gb"] - 0.5, gpu["vram_gb"] - 0.5 + max(0.0, ram - 4)
        where = f"your {gpu['name']} ({gpu['vram_gb']:g} GB)"
    elif runs_on == "apple":
        fast = room = ram * 0.67 - 1
        where = f"the {gpu['name']} with the shared {ram:g} GB"
    else:
        fast, room = 0.0, max(ram - 3, ram * 0.65)                     # what is left beside the system and WESLA
        where = "the processor"
    cap = _cpu_size_cap(hw)
    models = []
    for m in CATALOG:
        m = dict(m, installed=m["name"] in installed)
        if m["need"] > room:
            m["fit"], m["note"] = "too-big", f"Needs about {m['need']:g} GB of memory; this computer has {ram:g} GB" + \
                (f" and {gpu['vram_gb']:g} GB on the graphics card." if runs_on == "gpu" else ".")
        elif runs_on != "cpu":
            if m["need"] <= fast:
                m["fit"], m["note"] = "fast", f"Runs on {where}: fast."
            else:
                m["fit"], m["note"] = "slow", "Too big for the graphics card's memory, so part of it runs on the processor: slower."
        elif m["size"] <= cap:
            m["fit"], m["note"] = "fast", "Runs well on this processor."
        else:
            m["fit"], m["note"] = "slow", "Runs on the processor: " + ("slower" if m["size"] <= 5 else "slow") + " for a model this size."
        if not m["installed"] and free is not None and m["size"] > free - 2:
            m["fit"], m["note"] = "no-disk", f"Needs {m['size']:g} GB of disk; {free:g} GB is free on {hw['disk']['drive']}."
        models.append(m)

    picks, notes, left = [], [], (free - 2) if free is not None else 1e9
    for role, job in JOBS.items():
        if role == "vision" and runs_on == "cpu" and ram < 12:
            notes.append("No photo model ticked: it needs about 12 GB of memory next to the others on a processor. You can still add one.")
            continue
        options = [m for m in models if m["role"] == role and (m["fit"] == "fast" or role == "base" and m["fit"] == "slow")]
        choice = next((m for m in options if m["installed"] or m["size"] <= left), None)
        if choice:
            choice["recommended"] = True
            picks.append(choice["name"])
            left -= 0 if choice["installed"] else choice["size"]
        elif options:
            notes.append(f"Not enough free disk space for a model for {job}.")
    if runs_on == "gpu":
        notes.insert(0, f"Models run on {where}, so WESLA ticks the strongest ones that fit in its memory.")
    elif runs_on == "apple":
        notes.insert(0, f"Models run on {where}, so WESLA ticks the strongest ones that fit.")
    else:
        notes.insert(0, "No graphics card Ollama can use, so models run on the processor: WESLA ticks models that answer quickly on it."
                     + (" Bigger ones work too, but answer slowly." if ram >= 12 else ""))
    if free is not None and free < 15:
        notes.append(f"Only {free:g} GB is free on {hw['disk']['drive']}. Each model needs its size in disk space.")
    download = round(sum(m["size"] for m in models if m["name"] in picks and not m["installed"]), 2)
    return dict(models=models, picks=picks, notes=notes, download_gb=download, runs_on=runs_on)


def report(installed: set[str] | frozenset = frozenset()) -> str:
    """`wesla scan`: the computer and the models that suit it, as text."""
    hw = scan()
    advice = suggest(hw, installed)
    out = ["This computer"] + [f"  {label:<10} {text}" for label, text in summary(hw)] + ["", "Suggested models"]
    for m in advice["models"]:
        if m.get("recommended"):
            state = "installed" if m["installed"] else f"{m['size']:g} GB"
            out.append(f"  {m['name']:<22} {JOBS[m['role']]:<18} {state:<10} {m['note']}")
    out += [""] + [f"  {n}" for n in advice["notes"]]
    if advice["download_gb"]:
        out.append(f"  The suggested models are {advice['download_gb']:g} GB to download. WESLA's Setup page downloads them.")
    return "\n".join(out)
