"""Downloads WESLA does for the user from its Setup and Settings pages, as background jobs with progress:
Ollama models, the picture models (with their own Python environment), and the coding/design skills.

Nothing here runs on its own: each job starts when the user clicks, and says what it downloads and how big.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from uuid import uuid4

import requests

from .home import data_dir
from .log import get_logger

log = get_logger(__name__)

# ---------- what to suggest ----------
# every model WESLA suggests, best first within a job; hardware.suggest() picks those that suit this computer
from .hardware import CATALOG as OLLAMA_SUGGESTIONS  # noqa: E402
PICTURE_MODELS = {
    "hyper-sd": dict(name="Hyper-SD SDXL 1-step (best)", size=4.6, ram=12,
                     why="Detailed 640x640 pictures in about 15 s on a CPU. Also needs a 1.3 GB picture environment.",
                     repos=["rupeshs/hyper-sd-sdxl-1-step-openvino-int8", "rupeshs/taesdxl-openvino"]),
    "sdxs": dict(name="SDXS-512 (small, fast)", size=2.7, ram=6,
                 why="Simple 512x512 pictures in a few seconds. Uses WESLA's own environment.", repos=["IDKiro/sdxs-512-0.9"]),
}
SDXS_FILES = ["model_index.json", "scheduler/*", "tokenizer/*", "text_encoder/config.json", "text_encoder/model.safetensors",
              "unet/config.json", "unet/diffusion_pytorch_model.safetensors", "vae/*"]
# the picture environment, as tested: OpenVINO runs the SDXL model on the CPU
PICTURE_ENV = ["optimum-intel[openvino]==2.4.0", "openvino==2026.5.1", "optimum==2.3.1", "diffusers==0.43.0",
               "transformers==5.15.1", "huggingface-hub==1.33.0", "pillow", "numpy"]
SKILL_REPOS = ["obra/superpowers", "mattpocock/skills", "addyosmani/agent-skills", "anthropics/skills", "jezweb/claude-skills",
               "Leonxlnx/taste-skill", "nextlevelbuilder/ui-ux-pro-max-skill", "hugohe3/ppt-master", "zarazhangrui/frontend-slides"]


def ram_gb() -> float:
    from . import hardware
    return hardware.scan()["ram_gb"]


def recommended(ram: float, cores: int = 8, free_gb: float = 500.0) -> list[str]:
    """The models ticked for a computer with this much memory and no graphics card Ollama uses."""
    from . import hardware
    hw = dict(ram_gb=ram, cpu=dict(name="", cores=cores, threads=cores), gpus=[], gpu=None, runs_on="cpu",
              disk=dict(drive="C:", free_gb=free_gb))
    return hardware.suggest(hw)["picks"]


# ---------- jobs ----------
class JobStopped(Exception):
    """Raised inside a job's work when the user pauses or cancels it."""


class Job:
    def __init__(self, kind: str, title: str, work, cleanup=None, can_pause: bool = True):
        self.id, self.kind, self.title = uuid4().hex[:12], kind, title
        self.status, self.done, self.total, self.message, self.error = "running", 0, 0, "Starting…", ""
        self.started = time.time()
        self.work, self.cleanup, self.can_pause = work, cleanup, can_pause
        self.state: dict = {}             # what a resumed job needs (e.g. the next repository)
        self.proc: subprocess.Popen | None = None
        self._stop = threading.Event()
        self._why = ""

    def view(self) -> dict:
        return dict(id=self.id, kind=self.kind, title=self.title, status=self.status, done=self.done, total=self.total,
                    message=self.message, error=self.error, can_pause=self.can_pause,
                    percent=min(100, round(100 * self.done / self.total)) if self.total else None)

    def check(self) -> None:
        if self._stop.is_set():
            raise JobStopped(self._why)

    def wait(self, seconds: float) -> bool:
        """Sleep, waking early when the user pauses or cancels. True when stopped."""
        return self._stop.wait(seconds)

    def stop(self, why: str) -> None:
        self._why = why
        self._stop.set()
        if self.proc and self.proc.poll() is None:
            _kill(self.proc)

    def run_process(self, command: list[str], **kw) -> subprocess.CompletedProcess:
        """A child process the user can stop: pausing or cancelling kills it."""
        kw.setdefault("creationflags", getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     encoding="utf-8", errors="replace", **kw)
        out, _ = self.proc.communicate()
        code, self.proc = self.proc.returncode, None
        self.check()
        return subprocess.CompletedProcess(command, code, out, "")


def _kill(proc: subprocess.Popen) -> None:
    """The process and its children (uv and pip start their own)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        proc.kill()


JOBS: dict[str, Job] = {}


def _run(job: Job) -> None:
    job._stop.clear()
    job.status, job.error = "running", ""

    def go():
        try:
            job.work(job)
            job.status, job.message = "done", job.message if job.message != "Starting…" else "Done"
            job.done = job.total or job.done
        except JobStopped:
            if job._why == "pause":
                job.status, job.message = "paused", "Paused. Resume to continue from where it stopped."
            else:
                job.status, job.message = "cancelled", "Cancelled."
                _clean(job)
        except Exception as exc:
            log.exception("job %s failed", job.title)
            job.status, job.error = "failed", f"{exc!s:.400}"
    threading.Thread(target=go, daemon=True, name=f"job-{job.kind}").start()


def _clean(job: Job) -> None:
    if job.cleanup:
        try:
            job.cleanup(job)
        except Exception as exc:
            log.warning("cleaning up %s: %s", job.title, exc)


def start(kind: str, title: str, work, cleanup=None, can_pause: bool = True) -> Job:
    same = next((j for j in JOBS.values() if j.title == title and j.status in ("running", "paused")), None)
    if same:
        if same.status == "paused":
            _run(same)
        return same
    job = Job(kind, title, work, cleanup, can_pause)
    JOBS[job.id] = job
    _run(job)
    return job


def pause(job_id: str) -> Job:
    job = JOBS[job_id]
    if job.status == "running" and job.can_pause:
        job.stop("pause")
    return job


def resume(job_id: str) -> Job:
    """Continue a paused download, or try a failed one again."""
    job = JOBS[job_id]
    if job.status in ("paused", "failed"):
        _run(job)
    return job


def cancel(job_id: str) -> Job:
    job = JOBS[job_id]
    if job.status == "running":
        job.stop("cancel")
    elif job.status in ("paused", "failed"):
        job.status, job.message, job.error = "cancelled", "Cancelled.", ""
        _clean(job)
    return job


# ---------- Ollama ----------
def ollama_exe() -> str | None:
    found = shutil.which("ollama")
    if found:
        return found
    for path in (r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe", r"%ProgramFiles%\Ollama\ollama.exe",
                 "/usr/local/bin/ollama", "/Applications/Ollama.app/Contents/Resources/ollama"):
        path = os.path.expandvars(path)
        if os.path.exists(path):
            return path
    return None


def ollama_status(url: str) -> dict:
    try:
        tags = requests.get(url.rstrip("/") + "/api/tags", timeout=3).json().get("models", [])
        models = [dict(name=m["name"], size=round(m.get("size", 0) / 2**30, 2), family=(m.get("details") or {}).get("family", ""))
                  for m in tags]
        return dict(installed=True, running=True, models=sorted(models, key=lambda m: m["name"]))
    except Exception:
        return dict(installed=bool(ollama_exe()), running=False, models=[])


def start_ollama(url: str) -> bool:
    exe = ollama_exe()
    if not exe:
        return False
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
    for _ in range(30):
        time.sleep(0.5)
        if ollama_status(url)["running"]:
            return True
    return False


def install_ollama() -> Job:
    """Ollama itself, with winget on Windows (the user clicked Install). Elsewhere: the official script."""
    def work(job: Job):
        if os.name == "nt":
            winget = shutil.which("winget")
            if not winget:
                raise RuntimeError("winget isn't available. Download Ollama from https://ollama.com/download")
            job.message = "Installing Ollama with winget (about 1 GB)… Windows may ask you to allow it."
            run = subprocess.run([winget, "install", "--id", "Ollama.Ollama", "--exact", "--silent", "--disable-interactivity",
                                  "--accept-package-agreements", "--accept-source-agreements"], capture_output=True, text=True,
                                 timeout=1800, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if run.returncode != 0 and not ollama_exe():
                raise RuntimeError((run.stdout + run.stderr)[-400:] or "winget couldn't install Ollama")
        else:
            raise RuntimeError("Install Ollama with: curl -fsSL https://ollama.com/install.sh | sh")
        job.message = "Ollama is installed."
    return start("ollama-install", "Install Ollama", work)


def pull(url: str, name: str) -> Job:
    def work(job: Job):
        from .llm import forget_installed
        parts: dict[str, list[int]] = {}
        with requests.post(url.rstrip("/") + "/api/pull", json={"model": name, "stream": True}, stream=True, timeout=(10, 600)) as r:
            if r.status_code >= 400:
                raise RuntimeError(r.text[:300])
            for line in r.iter_lines():
                job.check()                   # closing the stream stops Ollama's download; it keeps the part it has
                if not line:
                    continue
                event = json.loads(line)
                if event.get("error"):
                    raise RuntimeError(event["error"])
                if event.get("digest") and event.get("total"):
                    parts[event["digest"]] = [event.get("completed", 0), event["total"]]
                job.done = sum(p[0] for p in parts.values())
                job.total = sum(p[1] for p in parts.values())
                job.message = event.get("status", "")
        forget_installed()
        job.message = f"{name} is ready."

    def cleanup(job: Job):
        job.done = 0
        job.message = "Cancelled. Ollama removes the part it downloaded the next time it starts."
    return start("ollama-pull", f"Download {name}", work, cleanup)


def delete_model(url: str, name: str) -> None:
    from .llm import forget_installed
    r = requests.delete(url.rstrip("/") + "/api/delete", json={"model": name}, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(r.text[:200])
    forget_installed()


# ---------- pictures ----------
def picture_status() -> dict:
    from .creator import ImageMaker
    maker = ImageMaker()
    return dict(best=maker.best_available(), fallback=maker.fallback_available())


def _folder_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.exists() else 0


def _repo_size(repo: str, patterns: list[str] | None = None) -> int:
    from fnmatch import fnmatch
    from huggingface_hub import HfApi
    info = HfApi().model_info(repo, files_metadata=True)
    return sum(s.size or 0 for s in info.siblings if not patterns or any(fnmatch(s.rfilename, p) for p in patterns))


def _uv() -> str | None:
    """uv (Astral's fast Python installer): WESLA's own copy, or the code runner's."""
    here = Path(sys.executable).parent
    for candidate in (here / "uv.exe", here / "uv", data_dir() / "runner" / "python-env" / "Scripts" / "uv.exe"):
        if candidate.exists():
            return str(candidate)
    return shutil.which("uv")


_DOWNLOAD = ("import sys\nfrom huggingface_hub import snapshot_download\n"
             "repo, folder, patterns = sys.argv[1], sys.argv[2], sys.argv[3]\n"
             "snapshot_download(repo, local_dir=folder or None, allow_patterns=patterns.split('|') if patterns else None)\n")


def _cache_folder(repo: str) -> Path:
    from huggingface_hub import constants
    return Path(constants.HF_HUB_CACHE) / ("models--" + repo.replace("/", "--"))


def install_picture_model(which: str) -> Job:
    spec = PICTURE_MODELS[which]
    models = data_dir() / "image-models"
    env = data_dir() / "image-env"
    if which == "hyper-sd":
        targets = [(repo, models / repo.split("/")[1], None) for repo in spec["repos"]]
    else:
        targets = [(spec["repos"][0], None, SDXS_FILES)]
    had = {repo for repo, folder, _ in targets if (folder or _cache_folder(repo)).exists()}

    def work(job: Job):
        if which == "hyper-sd":
            python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            if not (env / ".wesla-ready").exists() and not python.exists():
                uv = _uv()
                if not uv:
                    job.run_process([sys.executable, "-m", "pip", "install", "-q", "uv"])
                    uv = _uv()
                job.message = "Making the picture environment (OpenVINO, about 1.3 GB, a few minutes)…"
                try:
                    made = job.run_process([uv, "venv", "--python", "3.12", str(env)])
                    if made.returncode == 0:
                        made = job.run_process([uv, "pip", "install", "--python", str(python), *PICTURE_ENV])
                except JobStopped:
                    shutil.rmtree(env, ignore_errors=True)      # half an environment is no use: made again on resume
                    raise
                if made.returncode != 0:
                    shutil.rmtree(env, ignore_errors=True)
                    raise RuntimeError("Couldn't make the picture environment: " + made.stdout[-300:])
                (env / ".wesla-ready").write_text("ok")
        job.message = "Checking the download size…"
        job.total = sum(_repo_size(repo, patterns) for repo, _, patterns in targets)
        folders = [folder or _cache_folder(repo) for repo, folder, _ in targets]
        for repo, folder, patterns in targets:
            job.message = f"Downloading {repo}…"
            job.proc = subprocess.Popen([sys.executable, "-c", _DOWNLOAD, repo, str(folder or ""), "|".join(patterns or [])],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            while job.proc and job.proc.poll() is None:
                job.done = min(job.total, sum(_folder_size(f) for f in folders))
                if job.wait(1):
                    break
            job.check()
            if job.proc.returncode != 0:
                raise RuntimeError(f"Downloading {repo} failed: " + (job.proc.stderr.read() or "")[-300:])
            job.proc = None
        job.done = job.total
        job.message = f"{spec['name']} is ready."

    def cleanup(job: Job):
        for repo, folder, _ in targets:          # only what this download started; a model there before stays
            if repo not in had:
                shutil.rmtree(folder or _cache_folder(repo), ignore_errors=True)
        job.done = 0
    return start("picture", f"Download {spec['name']}", work, cleanup)


# ---------- skills ----------
MAX_ZIP = 300 * 2**20         # a skills repository is text; anything bigger is not one
GITHUB = re.compile(r"^(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/tree/([^/\s]+)(?:/(\S*?))?)?/?$"
                    r"|^([\w.-]+)/([\w.-]+)$", re.I)


def parse_repo(text: str) -> dict:
    """'owner/name', or a GitHub link, optionally to a branch and folder (github.com/o/r/tree/main/skills)."""
    m = GITHUB.match(text.strip())
    if not m:
        raise ValueError("Give a GitHub repository like owner/name or https://github.com/owner/name")
    owner, name = (m.group(1), m.group(2)) if m.group(1) else (m.group(5), m.group(6))
    if name.endswith(".git"):
        name = name[:-4]
    return dict(owner=owner, name=name, ref=m.group(3) or "HEAD", path=(m.group(4) or "").strip("/"),
                repo=f"{owner}/{name}")


def _skill_folder(repo: str) -> Path:
    return data_dir() / "skills" / repo.replace("/", "_")


def _count(folder: Path) -> int:
    return sum(1 for _ in folder.rglob("SKILL.md")) if folder.exists() else 0


def _download_repo(job: Job, spec: dict) -> int:
    """One repository's skills: Markdown, CSV and licence files only, nothing that runs. Returns how many."""
    url = f"https://codeload.github.com/{spec['owner']}/{spec['name']}/zip/{spec['ref']}"
    try:
        return _fetch_repo(job, spec, url)
    except (requests.ConnectionError, requests.Timeout):
        raise RuntimeError("Couldn't reach GitHub to download the skills. Check the internet connection, then press Try again.") from None


def _fetch_repo(job: Job, spec: dict, url: str) -> int:
    with requests.get(url, stream=True, timeout=(15, 120)) as r:
        if r.status_code == 404:
            raise RuntimeError(f"{spec['repo']} wasn't found on GitHub (it must be a public repository).")
        r.raise_for_status()
        buf = io.BytesIO()
        for part in r.iter_content(1 << 20):
            job.check()
            buf.write(part)
            if buf.tell() > MAX_ZIP:
                raise RuntimeError(f"{spec['repo']} is over 300 MB: that is not a skills repository.")
    target = _skill_folder(spec["repo"])
    staging = target.with_name(target.name + ".new")
    shutil.rmtree(staging, ignore_errors=True)
    prefix = spec["path"] + "/" if spec["path"] else ""
    with zipfile.ZipFile(buf) as z:
        for name in z.namelist():
            inner = name.split("/", 1)[1] if "/" in name else ""
            if not inner or name.endswith("/") or not inner.startswith(prefix):
                continue
            base = inner.rsplit("/", 1)[-1]
            if base.lower().endswith((".md", ".csv")) or base.upper().startswith("LICENSE"):
                path = (staging / inner).resolve()
                if staging.resolve() in path.parents:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(z.read(name))
    found = _count(staging)
    if found:
        shutil.rmtree(target, ignore_errors=True)
        staging.rename(target)
    else:
        shutil.rmtree(staging, ignore_errors=True)
    return found


def _reindex() -> None:
    from . import skills
    skills.library.cache_clear()
    skills._tables.cache_clear()


def skills_count() -> int:
    from . import skills
    try:
        return len(skills.library())
    except Exception:
        return 0


def user_repos() -> list[dict]:
    from .providers import load_settings
    return [r for r in (load_settings().get("skill_repos") or []) if isinstance(r, dict) and r.get("repo")]


def removed_builtin() -> set[str]:
    """Built-in repositories the user removed: WESLA doesn't download them again until they are added back."""
    from .providers import load_settings
    return {r for r in (load_settings().get("skills_removed") or []) if r in SKILL_REPOS}


def _set_removed(removed: set[str]) -> None:
    from .providers import save_settings
    save_settings({"skills_removed": sorted(removed) or None})


def skill_repos() -> list[dict]:
    """Every skills repository WESLA has, the 9 it comes with and those the user added."""
    added = {r["repo"]: r for r in user_repos()}
    removed = removed_builtin()
    out = []
    for repo in SKILL_REPOS + [r for r in added if r not in SKILL_REPOS]:
        out.append(dict(repo=repo, skills=_count(_skill_folder(repo)), builtin=repo in SKILL_REPOS, removed=repo in removed,
                        url=f"https://github.com/{repo}" + (f"/tree/{added[repo]['ref']}/{added[repo]['path']}" if repo in added and added[repo].get("path") else "")))
    return out


def missing_builtin() -> list[str]:
    return [r for r in SKILL_REPOS if r not in removed_builtin() and not _count(_skill_folder(r))]


def ensure_skills() -> Job | None:
    """At start: download the built-in skills that aren't here yet (the first start, or after a failed download)."""
    busy = any(j.kind == "skills" and j.status in ("running", "paused") for j in JOBS.values())
    return None if busy or not missing_builtin() else install_skills(only_missing=True)


def install_skills(only_missing: bool = False) -> Job:
    """Update every skills repository: the built-in ones (except those the user removed) and those the user added."""
    def work(job: Job):
        removed = removed_builtin()
        specs = [parse_repo(r) for r in SKILL_REPOS if r not in removed] + [r for r in user_repos() if r["repo"] not in SKILL_REPOS]
        if only_missing:
            specs = [s for s in specs if s["repo"] in missing_builtin()]
        job.total = len(specs)
        start_at = job.state.get("next", 0)
        for i, spec in enumerate(specs[start_at:], start_at):
            job.message = f"Downloading {spec['repo']}…"
            job.done = i
            _download_repo(job, spec)
            job.state["next"] = i + 1
        job.state.clear()
        _reindex()
        job.message = f"{skills_count()} skills ready."

    def cleanup(job: Job):
        job.state.clear()
        _reindex()                               # repositories finished before the cancel stay
    return start("skills", "Download skills", work, cleanup)


def add_skill_repo(text: str) -> Job:
    """Skills from any public GitHub repository: downloaded, kept with the others, used when they fit a request."""
    from .providers import save_settings
    spec = parse_repo(text)

    def work(job: Job):
        job.total = 1
        job.message = f"Downloading {spec['repo']}…"
        found = _download_repo(job, spec)
        if not found:
            raise RuntimeError(f"No skills in {spec['repo']}{'/' + spec['path'] if spec['path'] else ''}: a skill is a folder "
                               "with a SKILL.md file that starts with its name and description.")
        repos = [r for r in user_repos() if r["repo"] != spec["repo"]] + [spec]
        if spec["repo"] not in SKILL_REPOS:
            save_settings({"skill_repos": repos})
        else:                                          # a built-in one the user had removed comes back
            _set_removed(removed_builtin() - {spec["repo"]})
        _reindex()
        job.done = 1
        job.state["found"] = found
        job.message = f"Added {found} skill{'s' if found != 1 else ''} from {spec['repo']}."
    return start("skills", f"Add skills from {spec['repo']}", work)


def remove_skill_repo(repo: str) -> None:
    from .providers import save_settings
    if repo not in {r["repo"] for r in skill_repos()}:
        raise KeyError(repo)
    shutil.rmtree(_skill_folder(repo), ignore_errors=True)
    if repo in SKILL_REPOS:
        _set_removed(removed_builtin() | {repo})
    else:
        save_settings({"skill_repos": [r for r in user_repos() if r["repo"] != repo]})
    _reindex()
